import {
  assertSmallWorkflowPayload,
  buildCorrelationHeaders,
  classifyHttpStatusError,
  FatalError,
  RetryableError,
  runStep,
  type BlobRef,
  type PlannedToolInvocationRef,
  type ProviderCallStepInput,
  type ProviderCallStepOutput,
  type WorkflowRunContext,
} from "../contracts";

interface FastApiProviderGatewayResponse {
  readonly provider: string;
  readonly model: string;
  readonly capability: string;
  readonly response_blob_ref: BlobRef;
  readonly response_sha256: string;
  readonly assistant_summary?: string;
  readonly input_units?: number;
  readonly output_units?: number;
  readonly estimated_cost_usd?: string;
  readonly latency_ms?: number;
  readonly provider_state_ref?: string | null;
  readonly planned_tools?: readonly PlannedToolInvocationRef[];
  readonly artifact_ref?: ProviderCallStepOutput["artifactRef"];
}

/**
 * Durable step that executes a single model/provider call via Metuse AI's
 * tenant-isolated FastAPI provider router.
 *
 * Raw prompts and large responses never live inside workflow state: only
 * immutable `BlobRef` pointers and SHA-256 digests cross the step boundary.
 */
export async function providerCallStep(
  ctx: WorkflowRunContext,
  input: ProviderCallStepInput
): Promise<ProviderCallStepOutput> {
  if (!input.promptBlobRef.sha256 || input.promptBlobRef.sha256.length !== 64) {
    throw new FatalError("providerCallStep requires a valid 64-char SHA-256 prompt BlobRef.", {
      code: "VALIDATION_ERROR",
      httpStatus: 422,
    });
  }

  const requestEnvelope = {
    session_id: input.sessionId,
    turn_id: input.turnId,
    capability: input.capability,
    output_schema_id: input.outputSchemaId,
    prompt_version: input.promptVersion,
    prompt_blob_ref: input.promptBlobRef,
    request_sha256: input.requestSha256,
    primary_provider: input.primaryProvider ?? "meta_muse",
    primary_model: input.primaryModel ?? null,
    is_approved_external_action: Boolean(input.isApprovedExternalAction),
    workflow_run_id: ctx.runId,
    deployment_id: ctx.deploymentId,
  };
  assertSmallWorkflowPayload(requestEnvelope, "providerCallStep:request");

  return runStep(
    ctx,
    {
      stepName: `providerCallStep:${input.capability}`,
      idempotencyKey: input.idempotencyKey,
      maxAttempts: 3,
      baseDelayMs: 400,
      maxDelayMs: 8_000,
    },
    async (attempt) => {
      const fetchFn = ctx.fetchImpl ?? fetch;
      const baseUrl = ctx.apiBaseUrl.replace(/\/+$/, "");
      const url = `${baseUrl}/api/v1/workspaces/${encodeURIComponent(
        ctx.trace.workspace_id
      )}/ai/sessions/${encodeURIComponent(input.sessionId)}/turns/${encodeURIComponent(
        input.turnId
      )}/provider-call`;

      let response: Response;
      try {
        response = await fetchFn(url, {
          method: "POST",
          headers: buildCorrelationHeaders(ctx, input.idempotencyKey),
          body: JSON.stringify({ ...requestEnvelope, attempt_number: attempt }),
          signal: ctx.signal,
        });
      } catch (err) {
        throw new RetryableError(
          `Network error reaching Metuse provider gateway: ${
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

      const data = (await response.json()) as FastApiProviderGatewayResponse;
      if (!data.response_blob_ref || !data.response_sha256) {
        throw new FatalError("Provider gateway response omitted response_blob_ref or SHA-256.", {
          code: "SCHEMA_VALIDATION_FAILED",
          errorClass: "schema_invalid",
          httpStatus: 502,
        });
      }

      return {
        provider: data.provider,
        model: data.model,
        capability: data.capability,
        responseBlobRef: data.response_blob_ref,
        responseSha256: data.response_sha256,
        assistantSummary: data.assistant_summary ?? "",
        inputUnits: data.input_units ?? 0,
        outputUnits: data.output_units ?? 0,
        estimatedCostUsd: data.estimated_cost_usd ?? "0",
        latencyMs: data.latency_ms ?? 0,
        providerStateRef: data.provider_state_ref ?? null,
        plannedTools: data.planned_tools ?? [],
        artifactRef: data.artifact_ref ?? null,
      };
    }
  );
}
