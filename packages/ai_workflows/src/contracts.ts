/**
 * Canonical TypeScript contracts and Vercel Workflows-compatible durable
 * primitives for Metuse AI orchestration.
 *
 * Design invariants:
 * - Zero external runtime dependencies so strict typechecking works offline.
 * - Small payloads only: prompts, large results, and media travel as `BlobRef`
 *   pointers + SHA-256 digests rather than raw blobs in workflow state.
 * - Strict error classification: `RetryableError` vs `FatalError` vs
 *   `WorkflowCancelledError`.
 * - Every external side effect carries an `idempotencyKey`, `runId`,
 *   `deploymentId`, and `TraceContext`.
 */

export const WORKFLOW_CONTRACT_VERSION = "1.0" as const;
export const MAX_INLINE_WORKFLOW_BYTES = 16 * 1024;

// --- Shared Runtime Enums (aligned 1:1 with packages/shared/enums.py) ---

export type AiSessionStatus =
  | "active"
  | "waiting_approval"
  | "interrupted"
  | "completed"
  | "failed"
  | "cancelled"
  | "archived";

export type AiTurnStatus =
  | "queued"
  | "running"
  | "waiting_approval"
  | "interrupted"
  | "succeeded"
  | "failed"
  | "cancelled";

export type AiEventType =
  | "session_created"
  | "turn_queued"
  | "turn_started"
  | "text_delta"
  | "status_update"
  | "tool_requested"
  | "tool_started"
  | "tool_progress"
  | "tool_completed"
  | "approval_requested"
  | "approval_resolved"
  | "artifact_emitted"
  | "checkpoint_created"
  | "context_compacted"
  | "usage_recorded"
  | "turn_interrupted"
  | "turn_completed"
  | "turn_failed"
  | "session_archived"
  | "session_deleted";

export type AiEventSource =
  | "api"
  | "workflow"
  | "provider"
  | "tool"
  | "approval"
  | "webhook";

export type AiVisibility = "user" | "operator" | "internal" | "system";

export type AiCheckpointType =
  | "turn_start"
  | "tool_boundary"
  | "approval_wait"
  | "compaction"
  | "turn_complete"
  | "manual";

export type AiToolCallStatus =
  | "requested"
  | "approved"
  | "running"
  | "succeeded"
  | "failed"
  | "denied"
  | "cancelled";

export type AiToolScope =
  | "workspace.read"
  | "brand.read"
  | "asset.read"
  | "content.write"
  | "video.generate"
  | "publish.prepare"
  | "publish.execute"
  | "ads.read"
  | "ads.execute";

export type AiApprovalType =
  | "publish"
  | "message"
  | "spend"
  | "account_change"
  | "external_write"
  | "sensitive_data";

export type AiApprovalStatus =
  | "pending"
  | "approved"
  | "rejected"
  | "expired"
  | "superseded";

export type AiArtifactStatus =
  | "draft"
  | "validated"
  | "needs_review"
  | "approved"
  | "superseded"
  | "failed";

export type AiRetentionClass =
  | "transient_payload"
  | "event_payload"
  | "checkpoint"
  | "attachment"
  | "artifact"
  | "audit_required";

export type AiErrorClass =
  | "fatal"
  | "retryable"
  | "cancelled"
  | "approval_required"
  | "provider_disabled"
  | "schema_invalid";

export type SpecialistTaskType = "research" | "writing" | "seo_aeo" | "media_plan";

// --- Cross-Boundary Reference Types ---

export interface TraceContext {
  readonly tenant_id: string;
  readonly workspace_id: string;
  readonly client_id?: string | null;
  readonly session_id: string;
  readonly turn_id?: string | null;
  readonly run_id?: string | null;
  readonly request_id: string;
}

export interface ExternalRunRef {
  readonly provider: string;
  readonly external_id: string;
  readonly version: string;
}

export interface BlobRef {
  readonly bucket: string;
  readonly key: string;
  readonly sha256: string;
  readonly content_type: string;
  readonly size_bytes: number;
  readonly retention_class: AiRetentionClass;
  readonly redacted_preview?: Record<string, unknown>;
}

// --- Vercel Workflow SDK-Compatible Error Hierarchy ---

export interface RetryableErrorOptions {
  readonly code?: string;
  readonly retryAfterMs?: number;
  readonly httpStatus?: number;
  readonly cause?: unknown;
}

/**
 * Signals a transient failure that Vercel Workflows should retry with backoff.
 */
export class RetryableError extends Error {
  readonly retryable = true as const;
  readonly errorClass: AiErrorClass = "retryable";
  readonly code: string;
  readonly retryAfterMs?: number;
  readonly httpStatus?: number;
  readonly cause?: unknown;

  constructor(message: string, options: RetryableErrorOptions = {}) {
    super(message);
    this.name = "RetryableError";
    this.code = options.code ?? "AI_RETRYABLE_ERROR";
    this.retryAfterMs = options.retryAfterMs;
    this.httpStatus = options.httpStatus;
    this.cause = options.cause;
  }
}

export interface FatalErrorOptions {
  readonly code?: string;
  readonly errorClass?: Exclude<AiErrorClass, "retryable">;
  readonly httpStatus?: number;
  readonly cause?: unknown;
}

/**
 * Signals a non-retryable failure that must immediately terminate the step.
 */
export class FatalError extends Error {
  readonly retryable = false as const;
  readonly errorClass: Exclude<AiErrorClass, "retryable">;
  readonly code: string;
  readonly httpStatus?: number;
  readonly cause?: unknown;

  constructor(message: string, options: FatalErrorOptions = {}) {
    super(message);
    this.name = "FatalError";
    this.code = options.code ?? "INTERNAL_ERROR";
    this.errorClass = options.errorClass ?? "fatal";
    this.httpStatus = options.httpStatus;
    this.cause = options.cause;
  }
}

export class WorkflowCancelledError extends FatalError {
  constructor(message = "Workflow execution was cancelled.") {
    super(message, {
      code: "AI_TURN_CANCELLED",
      errorClass: "cancelled",
      httpStatus: 499,
    });
    this.name = "WorkflowCancelledError";
  }
}

// --- Durable Hook Primitives (matching Vercel Workflow `createHook` pattern) ---

export interface WorkflowHookWaitOptions {
  readonly timeoutMs?: number;
  readonly signal?: AbortSignal;
}

export interface WorkflowHook<TPayload> {
  readonly token: string;
  wait(options?: WorkflowHookWaitOptions): Promise<TPayload>;
  resolve(payload: TPayload): void;
  reject(error: Error): void;
}

interface PendingHookEntry<TPayload> {
  settled: boolean;
  resolvedValue?: TPayload;
  rejectedError?: Error;
  waiters: Array<{
    resolve: (value: TPayload) => void;
    reject: (error: Error) => void;
  }>;
}

/**
 * In-process registry backing `createHook` when running locally or in tests.
 * In Vercel Workflows production deployments, the runtime replaces this with
 * durable webhook/signal storage keyed by `token`.
 */
export class WorkflowHookRegistry {
  private readonly hooks = new Map<string, PendingHookEntry<unknown>>();

  register<TPayload>(token: string): WorkflowHook<TPayload> {
    let entry = this.hooks.get(token) as PendingHookEntry<TPayload> | undefined;
    if (!entry) {
      entry = { settled: false, waiters: [] };
      this.hooks.set(token, entry as PendingHookEntry<unknown>);
    }

    const activeEntry = entry;
    return {
      token,
      wait: (options?: WorkflowHookWaitOptions) =>
        new Promise<TPayload>((resolve, reject) => {
          if (options?.signal?.aborted) {
            reject(new WorkflowCancelledError("Aborted while awaiting durable hook."));
            return;
          }
          if (activeEntry.settled) {
            if (activeEntry.rejectedError) {
              reject(activeEntry.rejectedError);
            } else {
              resolve(activeEntry.resolvedValue as TPayload);
            }
            return;
          }

          let timer: ReturnType<typeof setTimeout> | undefined;
          const cleanup = () => {
            if (timer !== undefined) {
              clearTimeout(timer);
              timer = undefined;
            }
            if (options?.signal) {
              options.signal.removeEventListener("abort", onAbort);
            }
          };

          const waiter = {
            resolve: (value: TPayload) => {
              cleanup();
              resolve(value);
            },
            reject: (err: Error) => {
              cleanup();
              reject(err);
            },
          };

          const onAbort = () => {
            const idx = activeEntry.waiters.indexOf(waiter);
            if (idx >= 0) activeEntry.waiters.splice(idx, 1);
            waiter.reject(new WorkflowCancelledError("Workflow cancelled while waiting on hook."));
          };

          if (options?.signal) {
            options.signal.addEventListener("abort", onAbort, { once: true });
          }

          if (options?.timeoutMs && options.timeoutMs > 0) {
            timer = setTimeout(() => {
              const idx = activeEntry.waiters.indexOf(waiter);
              if (idx >= 0) activeEntry.waiters.splice(idx, 1);
              waiter.reject(
                new FatalError(`Durable hook '${token}' timed out after ${options.timeoutMs}ms.`, {
                  code: "AI_APPROVAL_EXPIRED",
                  errorClass: "fatal",
                  httpStatus: 408,
                })
              );
            }, options.timeoutMs);
          }

          activeEntry.waiters.push(waiter);
        }),
      resolve: (payload: TPayload) => {
        if (activeEntry.settled) return;
        activeEntry.settled = true;
        activeEntry.resolvedValue = payload;
        const waiters = activeEntry.waiters.splice(0);
        for (const w of waiters) {
          w.resolve(payload);
        }
      },
      reject: (error: Error) => {
        if (activeEntry.settled) return;
        activeEntry.settled = true;
        activeEntry.rejectedError = error;
        const waiters = activeEntry.waiters.splice(0);
        for (const w of waiters) {
          w.reject(error);
        }
      },
    };
  }

  resolve<TPayload>(token: string, payload: TPayload): void {
    this.register<TPayload>(token).resolve(payload);
  }

  reject(token: string, error: Error): void {
    this.register(token).reject(error);
  }
}

export function createHook<TPayload>(
  options: { readonly token: string },
  registry?: WorkflowHookRegistry
): WorkflowHook<TPayload> {
  const activeRegistry = registry ?? defaultHookRegistry;
  return activeRegistry.register<TPayload>(options.token);
}

export const defaultHookRegistry = new WorkflowHookRegistry();

// --- Workflow Run Context & Step Runner ---

export interface WorkflowEventSink {
  persistEvent(input: PersistEventStepInput): Promise<PersistEventStepOutput>;
}

export interface WorkflowRunContext {
  readonly runId: string;
  readonly deploymentId: string;
  readonly apiBaseUrl: string;
  readonly serviceToken?: string;
  readonly trace: TraceContext;
  readonly signal?: AbortSignal;
  readonly hooks?: WorkflowHookRegistry;
  readonly fetchImpl?: typeof fetch;
  readonly eventSink?: WorkflowEventSink;
  readonly checkCancelled?: () => Promise<boolean> | boolean;
}

export interface WorkflowStepOptions {
  readonly stepName: string;
  readonly idempotencyKey: string;
  readonly maxAttempts?: number;
  readonly baseDelayMs?: number;
  readonly maxDelayMs?: number;
}

export async function assertNotCancelled(ctx: WorkflowRunContext): Promise<void> {
  if (ctx.signal?.aborted) {
    throw new WorkflowCancelledError("Workflow signal aborted.");
  }
  if (ctx.checkCancelled) {
    const cancelled = await ctx.checkCancelled();
    if (cancelled) {
      throw new WorkflowCancelledError("Workflow turn cancellation flag detected.");
    }
  }
}

function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new WorkflowCancelledError("Cancelled during retry backoff."));
      return;
    }
    const timer = setTimeout(() => {
      if (signal) signal.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      reject(new WorkflowCancelledError("Cancelled during retry backoff."));
    };
    if (signal) {
      signal.addEventListener("abort", onAbort, { once: true });
    }
  });
}

/**
 * Durable step execution wrapper mirroring `"use step"` semantics:
 * - Enforces cancellation checks before each attempt.
 * - Retries only `RetryableError` with bounded exponential backoff.
 * - Propagates `FatalError` and `WorkflowCancelledError` immediately.
 */
export async function runStep<TResult>(
  ctx: WorkflowRunContext,
  options: WorkflowStepOptions,
  fn: (attempt: number) => Promise<TResult>
): Promise<TResult> {
  const maxAttempts = Math.max(1, options.maxAttempts ?? 3);
  const baseDelayMs = Math.max(50, options.baseDelayMs ?? 250);
  const maxDelayMs = Math.max(baseDelayMs, options.maxDelayMs ?? 10_000);

  let lastError: unknown;
  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    await assertNotCancelled(ctx);
    try {
      return await fn(attempt);
    } catch (error) {
      lastError = error;
      if (error instanceof WorkflowCancelledError) {
        throw error;
      }
      if (error instanceof FatalError) {
        throw error;
      }
      if (error instanceof RetryableError) {
        if (attempt >= maxAttempts) {
          throw error;
        }
        const computedDelay =
          error.retryAfterMs ?? Math.min(maxDelayMs, baseDelayMs * Math.pow(2, attempt - 1));
        await sleep(computedDelay, ctx.signal);
        continue;
      }
      // Unknown runtime errors are treated as fatal unless explicitly wrapped as RetryableError
      throw new FatalError(
        `Step '${options.stepName}' failed with unexpected error: ${
          error instanceof Error ? error.message : String(error)
        }`,
        { code: "INTERNAL_ERROR", cause: error }
      );
    }
  }

  throw lastError instanceof Error
    ? lastError
    : new FatalError(`Step '${options.stepName}' exhausted retries.`);
}

export function buildCorrelationHeaders(
  ctx: WorkflowRunContext,
  idempotencyKey?: string
): Record<string, string> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-Request-Id": ctx.trace.request_id,
    "X-Metuse-Workflow-Run-Id": ctx.runId,
    "X-Metuse-Deployment-Id": ctx.deploymentId,
    "X-Metuse-Workspace-Id": ctx.trace.workspace_id,
    "X-Metuse-Session-Id": ctx.trace.session_id,
  };
  if (ctx.trace.turn_id) {
    headers["X-Metuse-Turn-Id"] = ctx.trace.turn_id;
  }
  if (ctx.serviceToken) {
    headers.Authorization = `Bearer ${ctx.serviceToken}`;
  }
  if (idempotencyKey) {
    headers["Idempotency-Key"] = idempotencyKey;
  }
  return headers;
}

export function assertSmallWorkflowPayload(payload: unknown, label: string): void {
  const encoded = JSON.stringify(payload);
  if (encoded && encoded.length > MAX_INLINE_WORKFLOW_BYTES) {
    throw new FatalError(
      `Workflow payload '${label}' exceeds ${MAX_INLINE_WORKFLOW_BYTES} bytes (${encoded.length}). Store large payloads in object storage and pass a BlobRef instead.`,
      { code: "AI_PAYLOAD_TOO_LARGE", errorClass: "fatal", httpStatus: 413 }
    );
  }
}

export function classifyHttpStatusError(
  status: number,
  bodyText: string,
  errorCode?: string,
  retryAfterHeader?: string | null
): RetryableError | FatalError {
  const message = bodyText.trim() || `Runtime API returned HTTP ${status}`;
  if (status === 408 || status === 429 || status >= 500) {
    const parsedRetrySec = retryAfterHeader ? Number(retryAfterHeader) : NaN;
    const retryAfterMs =
      Number.isFinite(parsedRetrySec) && parsedRetrySec > 0 ? parsedRetrySec * 1000 : undefined;
    return new RetryableError(message, {
      code: errorCode ?? (status === 429 ? "RATE_LIMITED" : "SERVICE_UNAVAILABLE"),
      httpStatus: status,
      retryAfterMs,
    });
  }
  if (errorCode === "AI_TURN_CANCELLED") {
    return new WorkflowCancelledError(message);
  }
  const errorClass: Exclude<AiErrorClass, "retryable"> =
    errorCode === "AI_APPROVAL_REQUIRED"
      ? "approval_required"
      : errorCode === "PROVIDER_DISABLED" || errorCode === "AI_RUNTIME_DISABLED"
        ? "provider_disabled"
        : errorCode === "SCHEMA_VALIDATION_FAILED"
          ? "schema_invalid"
          : "fatal";

  return new FatalError(message, {
    code: errorCode ?? `HTTP_${status}`,
    errorClass,
    httpStatus: status,
  });
}

// --- Step & Workflow Input / Output Contracts ---

export interface PersistEventStepInput {
  readonly sessionId: string;
  readonly turnId?: string | null;
  readonly eventType: AiEventType;
  readonly source: AiEventSource;
  readonly visibility: AiVisibility;
  readonly idempotencyKey: string;
  readonly payload: Record<string, unknown>;
  readonly payloadBlobRef?: BlobRef | null;
  readonly payloadSha256?: string;
}

export interface PersistEventStepOutput {
  readonly eventId: string;
  readonly sequence: number;
  readonly createdAt: string;
}

export interface ProviderCallStepInput {
  readonly sessionId: string;
  readonly turnId: string;
  readonly capability: string;
  readonly outputSchemaId: string;
  readonly promptVersion: string;
  readonly promptBlobRef: BlobRef;
  readonly requestSha256: string;
  readonly idempotencyKey: string;
  readonly primaryProvider?: string;
  readonly primaryModel?: string | null;
  readonly isApprovedExternalAction?: boolean;
}

export interface PlannedToolInvocationRef {
  readonly toolCallId: string;
  readonly toolName: string;
  readonly toolVersion: string;
  readonly requestedScope: readonly AiToolScope[];
  readonly inputBlobRef: BlobRef;
  readonly inputSha256: string;
  readonly idempotencyKey: string;
}

export interface ProviderCallStepOutput {
  readonly provider: string;
  readonly model: string;
  readonly capability: string;
  readonly responseBlobRef: BlobRef;
  readonly responseSha256: string;
  readonly assistantSummary: string;
  readonly inputUnits: number;
  readonly outputUnits: number;
  readonly estimatedCostUsd: string;
  readonly latencyMs: number;
  readonly providerStateRef?: string | null;
  readonly plannedTools: readonly PlannedToolInvocationRef[];
  readonly artifactRef?: {
    readonly artifactId: string;
    readonly artifactType: string;
    readonly schemaId: string;
    readonly schemaVersion: string;
    readonly blobRef: BlobRef;
    readonly contentSha256: string;
    readonly status: AiArtifactStatus;
  } | null;
}

export interface ExecuteToolStepInput {
  readonly sessionId: string;
  readonly turnId: string;
  readonly toolCallId: string;
  readonly toolName: string;
  readonly toolVersion: string;
  readonly requestedScope: readonly AiToolScope[];
  readonly inputBlobRef: BlobRef;
  readonly inputSha256: string;
  readonly idempotencyKey: string;
  readonly approvalId?: string | null;
  readonly approvedSubjectSha256?: string | null;
}

export type ExecuteToolStepOutput =
  | {
      readonly status: "succeeded";
      readonly toolCallId: string;
      readonly resultBlobRef: BlobRef;
      readonly resultSha256: string;
      readonly redactedPreview: Record<string, unknown>;
    }
  | {
      readonly status: "approval_required";
      readonly toolCallId: string;
      readonly approvalId: string;
      readonly approvalType: AiApprovalType;
      readonly requiredPermission: string;
      readonly subjectSha256: string;
      readonly expiresAt: string;
    }
  | {
      readonly status: "denied" | "cancelled";
      readonly toolCallId: string;
      readonly reason: string;
    };

export interface ApprovalHookPayload {
  readonly approvalId: string;
  readonly decision: "approved" | "rejected";
  readonly subjectSha256: string;
  readonly reviewedByUserId?: string | null;
  readonly reviewNotes?: string | null;
  readonly decidedAt: string;
}

export interface AwaitApprovalWorkflowInput {
  readonly sessionId: string;
  readonly turnId: string;
  readonly toolCallId: string;
  readonly approvalId: string;
  readonly approvalType: AiApprovalType;
  readonly requiredPermission: string;
  readonly expectedSubjectSha256: string;
  readonly expiresAt: string;
}

export interface AwaitApprovalWorkflowOutput {
  readonly approvalId: string;
  readonly status: AiApprovalStatus;
  readonly subjectSha256: string;
  readonly reviewedByUserId?: string | null;
  readonly reviewNotes?: string | null;
  readonly decidedAt: string;
}

export interface ExecuteTurnWorkflowInput {
  readonly sessionId: string;
  readonly turnId: string;
  readonly turnNumber: number;
  readonly idempotencyKey: string;
  readonly inputBlobRef: BlobRef;
  readonly inputSha256: string;
  readonly capability: string;
  readonly outputSchemaId: string;
  readonly promptVersion?: string;
  readonly primaryProvider?: string;
  readonly primaryModel?: string | null;
  readonly prePlannedTools?: readonly PlannedToolInvocationRef[];
}

export interface ExecuteTurnWorkflowOutput {
  readonly turnId: string;
  readonly status: AiTurnStatus;
  readonly runRef: ExternalRunRef;
  readonly responseBlobRef?: BlobRef | null;
  readonly artifactBlobRef?: BlobRef | null;
  readonly completedToolCallIds: readonly string[];
  readonly pendingApprovalId?: string | null;
  readonly lastSequence: number;
  readonly inputUnits: number;
  readonly outputUnits: number;
}

export interface DelegateSpecialistWorkflowInput {
  readonly parentSessionId: string;
  readonly parentTurnId: string;
  readonly childSessionId: string;
  readonly childTurnId: string;
  readonly taskType: SpecialistTaskType;
  readonly skillId: string;
  readonly outputSchemaId: string;
  readonly inputBlobRef: BlobRef;
  readonly inputSha256: string;
  readonly idempotencyKey: string;
}

export interface DelegateSpecialistWorkflowOutput {
  readonly childSessionId: string;
  readonly childTurnId: string;
  readonly taskType: SpecialistTaskType;
  readonly status: AiTurnStatus;
  readonly artifactBlobRef: BlobRef | null;
  readonly artifactSha256: string | null;
  readonly inputUnits: number;
  readonly outputUnits: number;
}

export interface SessionTurnSignal {
  readonly kind: "turn" | "interrupt" | "resume" | "compact" | "delegate" | "complete";
  readonly turn?: ExecuteTurnWorkflowInput;
  readonly delegation?: DelegateSpecialistWorkflowInput;
  readonly reason?: string;
}

export interface MetuseSessionWorkflowInput {
  readonly sessionId: string;
  readonly personaId: string;
  readonly initialTurn?: ExecuteTurnWorkflowInput;
  readonly maxTurns?: number;
  readonly compactionThresholdRatio?: number;
}

export interface MetuseSessionWorkflowOutput {
  readonly sessionId: string;
  readonly finalStatus: AiSessionStatus;
  readonly completedTurnIds: readonly string[];
  readonly artifactBlobRefs: readonly BlobRef[];
  readonly lastSequence: number;
  readonly runRef: ExternalRunRef;
}
