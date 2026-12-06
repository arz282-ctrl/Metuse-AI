import {
  assertSmallWorkflowPayload,
  buildCorrelationHeaders,
  classifyHttpStatusError,
  FatalError,
  RetryableError,
  runStep,
  type AiApprovalType,
  type BlobRef,
  type ExecuteToolStepInput,
  type ExecuteToolStepOutput,
  type WorkflowRunContext,
} from "../contracts";

interface FastApiToolExecutionResponse {
  readonly status: "succeeded" | "approval_required" | "denied" | "cancelled";
  readonly tool_call_id: string;
  readonly result_blob_ref?: BlobRef;
  readonly result_sha256?: string;
  readonly redacted_preview?: Record<string, unknown>;
  readonly approval_id?: string;
  readonly approval_type?: AiApprovalType;
  readonly required_permission?: string;
  readonly subject_sha256?: string;
  readonly expires_at?: string;
  readonly reason?: string;
}

/**
 * Durable step that dispatches an allowlisted tool invocation through Metuse AI's
 * policy-enforced tool gateway.
 *
 * - Passes `inputBlobRef` + `inputSha256` (small payload invariant).
 * - Enforces idempotency via `Idempotency-Key`.
 * - Returns a structured `approval_required` outcome rather than throwing when
 *   human approval is needed, allowing `executeTurnWorkflow` to pause on a hook.
 */
export async function executeToolStep(
  ctx: WorkflowRunContext,
  input: ExecuteToolStepInput
): Promise<ExecuteToolStepOutput> {
  if (!input.idempotencyKey.trim()) {
    throw new FatalError("executeToolStep requires a non-empty idempotencyKey.", {
      code: "VALIDATION_ERROR",
      httpStatus: 422,
    });
  }

  const requestEnvelope = {
    session_id: input.sessionId,
    turn_id: input.turnId,
    tool_call_id: input.toolCallId,
    tool_name: input.toolName,
    tool_version: input.toolVersion,
    requested_scope: input.requestedScope,
    input_blob_ref: input.inputBlobRef,
    input_sha256: input.inputSha256,
    approval_id: input.approvalId ?? null,
    approved_subject_sha256: input.approvedSubjectSha256 ?? null,
    workflow_run_id: ctx.runId,
    deployment_id: ctx.deploymentId,
  };
  assertSmallWorkflowPayload(requestEnvelope, `executeToolStep:${input.toolName}`);

  return runStep(
    ctx,
    {
      stepName: `executeToolStep:${input.toolName}`,
      idempotencyKey: input.idempotencyKey,
      maxAttempts: 3,
      baseDelayMs: 300,
      maxDelayMs: 6_000,
    },
    async () => {
      const fetchFn = ctx.fetchImpl ?? fetch;
      const baseUrl = ctx.apiBaseUrl.replace(/\/+$/, "");
      const url = `${baseUrl}/api/v1/workspaces/${encodeURIComponent(
        ctx.trace.workspace_id
      )}/ai/tool-calls/${encodeURIComponent(input.toolCallId)}/execute`;

      let response: Response;
      try {
        response = await fetchFn(url, {
          method: "POST",
          headers: buildCorrelationHeaders(ctx, input.idempotencyKey),
          body: JSON.stringify(requestEnvelope),
          signal: ctx.signal,
        });
      } catch (err) {
        throw new RetryableError(
          `Network error executing tool '${input.toolName}': ${
            err instanceof Error ? err.message : String(err)
          }`,
          { code: "NETWORK_ERROR", cause: err }
        );
      }

      if (!response.ok) {
        const text = await response.text().catch(() => "");
        let parsedCode: string | undefined;
        try {
          const parsed = JSON.parse(text) as { error?: { code?: string } };
          parsedCode = parsed.error?.code;
        } catch {
          // Non-JSON error body
        }
        throw classifyHttpStatusError(
          response.status,
          text,
          parsedCode,
          response.headers.get("Retry-After")
        );
      }

      const data = (await response.json()) as FastApiToolExecutionResponse;
      if (data.status === "approval_required") {
        if (!data.approval_id || !data.subject_sha256 || !data.approval_type) {
          throw new FatalError(
            "Tool gateway requested approval without approval_id, approval_type, or subject_sha256.",
            { code: "SCHEMA_VALIDATION_FAILED", errorClass: "schema_invalid", httpStatus: 502 }
          );
        }
        return {
          status: "approval_required",
          toolCallId: data.tool_call_id,
          approvalId: data.approval_id,
          approvalType: data.approval_type,
          requiredPermission: data.required_permission ?? "ai:approve",
          subjectSha256: data.subject_sha256,
          expiresAt: data.expires_at ?? new Date(Date.now() + 3600_000).toISOString(),
        };
      }

      if (data.status === "denied" || data.status === "cancelled") {
        return {
          status: data.status,
          toolCallId: data.tool_call_id,
          reason: data.reason ?? `Tool '${input.toolName}' ${data.status}.`,
        };
      }

      if (!data.result_blob_ref || !data.result_sha256) {
        throw new FatalError(
          `Tool '${input.toolName}' succeeded without result_blob_ref or result_sha256.`,
          { code: "SCHEMA_VALIDATION_FAILED", errorClass: "schema_invalid", httpStatus: 502 }
        );
      }

      return {
        status: "succeeded",
        toolCallId: data.tool_call_id,
        resultBlobRef: data.result_blob_ref,
        resultSha256: data.result_sha256,
        redactedPreview: data.redacted_preview ?? {},
      };
    }
  );
}
