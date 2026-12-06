import {
  assertSmallWorkflowPayload,
  buildCorrelationHeaders,
  classifyHttpStatusError,
  RetryableError,
  runStep,
  type PersistEventStepInput,
  type PersistEventStepOutput,
  type WorkflowRunContext,
} from "../contracts";

interface FastApiEventResponse {
  readonly event_id?: string;
  readonly id?: string;
  readonly sequence?: number;
  readonly created_at?: string;
}

/**
 * Durable step that appends a redacted, schema-versioned product event to
 * Metuse AI's append-only `ai_events` stream.
 *
 * Uses `Idempotency-Key` so retries never create duplicate sequence numbers.
 */
export async function persistEventStep(
  ctx: WorkflowRunContext,
  input: PersistEventStepInput
): Promise<PersistEventStepOutput> {
  assertSmallWorkflowPayload(input.payload, `event:${input.eventType}`);

  return runStep(
    ctx,
    {
      stepName: `persistEventStep:${input.eventType}`,
      idempotencyKey: input.idempotencyKey,
      maxAttempts: 4,
      baseDelayMs: 200,
    },
    async (attempt) => {
      if (ctx.eventSink) {
        return ctx.eventSink.persistEvent(input);
      }

      const fetchFn = ctx.fetchImpl ?? fetch;
      const baseUrl = ctx.apiBaseUrl.replace(/\/+$/, "");
      const url = `${baseUrl}/api/v1/workspaces/${encodeURIComponent(
        ctx.trace.workspace_id
      )}/ai/sessions/${encodeURIComponent(input.sessionId)}/events`;

      const body = {
        turn_id: input.turnId ?? ctx.trace.turn_id ?? null,
        event_type: input.eventType,
        source: input.source,
        visibility: input.visibility,
        payload: {
          ...input.payload,
          workflow_run_id: ctx.runId,
          deployment_id: ctx.deploymentId,
          attempt,
        },
        payload_blob_ref: input.payloadBlobRef
          ? `${input.payloadBlobRef.bucket}/${input.payloadBlobRef.key}`
          : null,
        payload_sha256: input.payloadSha256 ?? input.payloadBlobRef?.sha256 ?? null,
      };

      let response: Response;
      try {
        response = await fetchFn(url, {
          method: "POST",
          headers: buildCorrelationHeaders(ctx, input.idempotencyKey),
          body: JSON.stringify(body),
          signal: ctx.signal,
        });
      } catch (err) {
        throw new RetryableError(
          `Network error persisting event '${input.eventType}': ${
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

      const json = (await response.json()) as FastApiEventResponse;
      return {
        eventId: json.event_id ?? json.id ?? input.idempotencyKey,
        sequence: typeof json.sequence === "number" ? json.sequence : 0,
        createdAt: json.created_at ?? new Date().toISOString(),
      };
    }
  );
}
