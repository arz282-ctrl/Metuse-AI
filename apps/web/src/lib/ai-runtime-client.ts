import { ApiClientError, getStoredAccessToken } from "@/lib/api-client";
import { webEnv } from "@/lib/env";
import type { ApiErrorEnvelope, WorkerTaskType } from "@/lib/types";

// --- Durable AI Runtime Contracts (aligned with packages/ai_runtime/contracts.py) ---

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

export type AiRuntimeKind = "muse" | "openai_compatible" | "local" | "other";

export type AiMessageRole =
  | "system"
  | "user"
  | "assistant"
  | "tool"
  | "approval"
  | "artifact";

export type AiVisibility = "user" | "operator" | "internal" | "system";

export type AiRedactionStatus = "clean" | "redacted" | "pending";

export type AiCheckpointType =
  | "turn_start"
  | "tool_boundary"
  | "approval_wait"
  | "compaction"
  | "turn_complete"
  | "manual";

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

export type AiMemoryScope =
  | "ephemeral"
  | "session"
  | "project"
  | "client"
  | "brand"
  | "workspace";

export interface ProviderPolicy {
  primary_provider: string;
  primary_model: string | null;
  allowed_providers: string[];
  denied_models: string[];
  fallback_providers: string[];
  allow_fallback_on_approved_action: boolean;
  max_attempts: number;
  timeout_seconds: number;
}

export interface MemoryPolicy {
  max_context_units: number;
  compaction_threshold_ratio: number;
  rolling_window_messages: number;
  allowed_scopes: AiMemoryScope[];
  persist_hidden_cot: false;
}

export interface AiSessionRecord {
  id: string;
  workspace_id: string;
  client_id: string | null;
  project_id: string | null;
  created_by_user_id: string;
  parent_session_id: string | null;
  status: AiSessionStatus;
  title: string | null;
  persona_id: string;
  persona_version: string;
  provider_policy?: ProviderPolicy;
  memory_policy?: MemoryPolicy;
  metadata: Record<string, unknown>;
  last_sequence: number;
  last_checkpoint_id: string | null;
  active_turn_id: string | null;
  started_at: string;
  last_activity_at: string;
  completed_at: string | null;
  archived_at: string | null;
  retention_until: string | null;
  created_at: string;
  updated_at: string;
}

export interface AiTurnRecord {
  id: string;
  session_id: string;
  workspace_id: string;
  turn_number: number;
  idempotency_key: string | null;
  client_message: Record<string, unknown>;
  input_blob_ref: string | null;
  input_sha256: string;
  status: AiTurnStatus;
  runtime_kind: AiRuntimeKind;
  provider: string | null;
  model: string | null;
  capability: string | null;
  workflow_run_id: string | null;
  attempt_count: number;
  max_attempts: number;
  stop_requested_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  last_heartbeat_at: string | null;
  error_code: string | null;
  error_summary: string | null;
  usage: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface AiMessageRecord {
  id: string;
  session_id: string;
  turn_id: string | null;
  workspace_id: string;
  ordinal: number;
  role: AiMessageRole;
  content: Record<string, unknown>;
  content_blob_ref: string | null;
  content_sha256: string;
  visibility: AiVisibility;
  redaction_status: AiRedactionStatus;
  created_at: string;
}

export interface AiEventRecord {
  id: string;
  session_id: string;
  turn_id: string | null;
  workspace_id: string;
  sequence: number;
  event_id: string;
  event_type: AiEventType;
  schema_version: string;
  payload: Record<string, unknown>;
  payload_blob_ref: string | null;
  payload_sha256: string;
  visibility: AiVisibility;
  source: AiEventSource;
  created_at: string;
}

export interface AiCheckpointRecord {
  id: string;
  session_id: string;
  turn_id: string | null;
  workspace_id: string;
  sequence: number;
  checkpoint_type: AiCheckpointType;
  state: Record<string, unknown>;
  state_blob_ref: string | null;
  state_sha256: string;
  context_summary: Record<string, unknown>;
  provider_state_ref: string | null;
  schema_version: string;
  created_at: string;
}

export interface AiToolCallRecord {
  id: string;
  session_id: string;
  turn_id: string;
  workspace_id: string;
  tool_name: string;
  tool_version: string;
  requested_scope: string[];
  input: Record<string, unknown>;
  input_sha256: string;
  status: AiToolCallStatus;
  approval_id: string | null;
  idempotency_key: string;
  result_preview: Record<string, unknown> | null;
  result_blob_ref: string | null;
  result_sha256: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface AiApprovalRecord {
  id: string;
  workspace_id: string;
  session_id: string;
  turn_id: string;
  tool_call_id: string;
  approval_type: AiApprovalType;
  requested_by_user_id: string | null;
  required_permission: string;
  scope: Record<string, unknown>;
  subject_sha256: string;
  status: AiApprovalStatus;
  reviewed_by_user_id: string | null;
  review_notes: string | null;
  expires_at: string;
  decided_at: string | null;
  created_at: string;
}

export interface AiArtifactRecord {
  id: string;
  workspace_id: string;
  session_id: string;
  turn_id: string;
  artifact_type: string;
  schema_id: string;
  schema_version: string;
  data: Record<string, unknown> | null;
  blob_ref: string | null;
  content_sha256: string;
  status: AiArtifactStatus;
  created_at: string;
  superseded_at: string | null;
}

export interface ContextReading {
  session_id: string;
  workspace_id: string;
  message_count: number;
  window_message_count: number;
  total_input_units: number;
  total_output_units: number;
  total_tool_units: number;
  max_context_units: number;
  headroom_units: number;
  utilization_ratio: number;
  compaction_recommended: boolean;
  has_durable_summary: boolean;
  memory_scopes: AiMemoryScope[];
  last_compaction_sequence: number | null;
}

export interface AiSessionDetailResponse {
  session: AiSessionRecord;
  turns: AiTurnRecord[];
  approvals: AiApprovalRecord[];
  artifacts: AiArtifactRecord[];
  tool_calls: AiToolCallRecord[];
  context: ContextReading | null;
  latest_checkpoint: AiCheckpointRecord | null;
  messages?: AiMessageRecord[];
  events?: AiEventRecord[];
}

export interface CreateSessionInput {
  client_id?: string | null;
  project_id?: string | null;
  title?: string | null;
  persona_id?: string;
  metadata?: Record<string, unknown>;
}

export interface ToolRequestInput {
  tool_name: string;
  arguments: Record<string, unknown>;
  requested_scope?: AiToolScope[];
}

export interface CreateTurnInput {
  message: string;
  task_type?: WorkerTaskType;
  tool_request?: ToolRequestInput;
  constraints?: Record<string, unknown>;
}

export interface CreateTurnResponse {
  turn: AiTurnRecord;
  events: AiEventRecord[];
  session: AiSessionRecord;
  pending_approval?: AiApprovalRecord | null;
  artifact?: AiArtifactRecord | null;
}

export interface ResumeSessionResponse {
  session: AiSessionRecord;
  turn?: AiTurnRecord | null;
  events: AiEventRecord[];
}

export interface CompactSessionResponse {
  checkpoint: AiCheckpointRecord;
  summary: Record<string, unknown> | string;
  context: ContextReading;
}

export interface AiEventReplayResponse {
  events: AiEventRecord[];
  last_sequence: number;
  has_gap: boolean;
}

export interface ResolveApprovalInput {
  decision: "approved" | "rejected";
  review_notes?: string;
  expected_subject_sha256?: string;
}

export interface ResolveApprovalResponse {
  approval: AiApprovalRecord;
  resumed_session?: AiSessionRecord | null;
  events: AiEventRecord[];
}

// --- Internal Authenticated Request Helper ---

async function runtimeRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getStoredAccessToken();
  const headers = new Headers(init.headers);
  if (!headers.has("Content-Type") && init.body) {
    headers.set("Content-Type", "application/json");
  }
  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  let response: Response;
  try {
    response = await fetch(`${webEnv.apiBaseUrl}${path}`, {
      ...init,
      headers,
      credentials: "include",
    });
  } catch {
    throw new ApiClientError(
      `Unable to reach Metuse AI Runtime at ${webEnv.apiBaseUrl}. Ensure FastAPI is running.`,
      0,
      "NETWORK_ERROR"
    );
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const contentType = response.headers.get("content-type") || "";
  const isJson = contentType.includes("application/json");
  const payload = isJson ? ((await response.json()) as unknown) : null;

  if (!response.ok) {
    const env = (payload ?? {}) as ApiErrorEnvelope;
    const message =
      env.error?.message ||
      env.detail ||
      `AI Runtime request failed with status ${response.status}`;
    const code = env.error?.code || `HTTP_${response.status}`;
    const requestId = env.error?.request_id || response.headers.get("X-Request-Id");
    throw new ApiClientError(message, response.status, code, requestId);
  }

  return payload as T;
}

export function generateIdempotencyKey(prefix = "ai"): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `${prefix}-${crypto.randomUUID()}`;
  }
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

// --- Tenant-Scoped FastAPI AI Runtime Client ---

export const aiRuntimeClient = {
  createSession: (workspaceId: string, input: CreateSessionInput = {}) =>
    runtimeRequest<AiSessionRecord>(`/api/v1/workspaces/${workspaceId}/ai/sessions`, {
      method: "POST",
      body: JSON.stringify(input),
    }),

  listSessions: (workspaceId: string) =>
    runtimeRequest<AiSessionRecord[]>(`/api/v1/workspaces/${workspaceId}/ai/sessions`),

  getSessionDetail: (workspaceId: string, sessionId: string) =>
    runtimeRequest<AiSessionDetailResponse>(
      `/api/v1/workspaces/${workspaceId}/ai/sessions/${sessionId}`
    ),

  createTurn: (
    workspaceId: string,
    sessionId: string,
    input: CreateTurnInput,
    idempotencyKey?: string
  ) =>
    runtimeRequest<CreateTurnResponse>(
      `/api/v1/workspaces/${workspaceId}/ai/sessions/${sessionId}/turns`,
      {
        method: "POST",
        headers: {
          "Idempotency-Key": idempotencyKey || generateIdempotencyKey("turn"),
        },
        body: JSON.stringify(input),
      }
    ),

  interruptSession: (workspaceId: string, sessionId: string, reason?: string) =>
    runtimeRequest<AiSessionRecord>(
      `/api/v1/workspaces/${workspaceId}/ai/sessions/${sessionId}/interrupt`,
      {
        method: "POST",
        body: JSON.stringify(reason ? { reason } : {}),
      }
    ),

  resumeSession: (workspaceId: string, sessionId: string, turnId?: string) =>
    runtimeRequest<ResumeSessionResponse>(
      `/api/v1/workspaces/${workspaceId}/ai/sessions/${sessionId}/resume`,
      {
        method: "POST",
        body: JSON.stringify(turnId ? { turn_id: turnId } : {}),
      }
    ),

  compactSession: (workspaceId: string, sessionId: string) =>
    runtimeRequest<CompactSessionResponse>(
      `/api/v1/workspaces/${workspaceId}/ai/sessions/${sessionId}/compact`,
      {
        method: "POST",
      }
    ),

  replayEvents: (workspaceId: string, sessionId: string, after = 0) =>
    runtimeRequest<AiEventReplayResponse>(
      `/api/v1/workspaces/${workspaceId}/ai/sessions/${sessionId}/events?after=${encodeURIComponent(
        String(Math.max(0, after))
      )}`
    ),

  listCheckpoints: (workspaceId: string, sessionId: string) =>
    runtimeRequest<AiCheckpointRecord[]>(
      `/api/v1/workspaces/${workspaceId}/ai/sessions/${sessionId}/checkpoints`
    ),

  getContext: (workspaceId: string, sessionId: string) =>
    runtimeRequest<ContextReading>(
      `/api/v1/workspaces/${workspaceId}/ai/sessions/${sessionId}/context`
    ),

  resolveApproval: (
    workspaceId: string,
    approvalId: string,
    input: ResolveApprovalInput
  ) =>
    runtimeRequest<ResolveApprovalResponse>(
      `/api/v1/workspaces/${workspaceId}/ai/approvals/${approvalId}/resolve`,
      {
        method: "POST",
        body: JSON.stringify(input),
      }
    ),

  cancelToolCall: (workspaceId: string, toolCallId: string, reason?: string) =>
    runtimeRequest<AiToolCallRecord>(
      `/api/v1/workspaces/${workspaceId}/ai/tool-calls/${toolCallId}/cancel`,
      {
        method: "POST",
        body: JSON.stringify(reason ? { reason } : {}),
      }
    ),
};

// --- Reconnecting Authenticated Fetch-Based SSE Stream Client ---

export type StreamConnectionState =
  | "idle"
  | "connecting"
  | "live"
  | "synced"
  | "reconnecting"
  | "gap_reloading"
  | "closed";

export interface AiEventStreamClientOptions {
  workspaceId: string;
  sessionId: string;
  initialSequence?: number;
  onEvent: (event: AiEventRecord) => void;
  onStateChange?: (
    state: StreamConnectionState,
    meta: { attempt: number; lastSequence: number }
  ) => void;
  onGapDetected?: (info: { expectedSequence: number; receivedSequence: number }) => void;
  onFullReload: () => Promise<number | void>;
  onError?: (error: Error) => void;
  baseBackoffMs?: number;
  maxBackoffMs?: number;
}

interface ParsedSseFrame {
  id: string | null;
  event: string | null;
  data: string;
}

const MAX_SEEN_EVENT_IDS = 2_000;

/**
 * Authenticated SSE stream client using `fetch` + `ReadableStream` so Bearer
 * tokens and `credentials: "include"` work reliably across origins.
 *
 * Guarantees:
 * - Monotonic cursor tracking (`lastSeenSequence`).
 * - Bounded `event_id` deduplication across replays & reconnects.
 * - Sequence gap detection (`event.sequence > lastSeenSequence + 1`) triggering
 *   automatic full-state reload before resuming cursor streaming.
 * - Exponential backoff reconnect with jitter on disconnect or transient failure.
 */
export class AiEventStreamClient {
  private readonly options: AiEventStreamClientOptions;
  private readonly seenEventIds = new Set<string>();
  private readonly seenOrder: string[] = [];
  private readonly baseBackoffMs: number;
  private readonly maxBackoffMs: number;

  private lastSeenSequence: number;
  private state: StreamConnectionState = "idle";
  private abortController: AbortController | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private reconnectAttempt = 0;
  private closed = false;
  private reloadInFlight: Promise<void> | null = null;

  constructor(options: AiEventStreamClientOptions) {
    this.options = options;
    this.lastSeenSequence = Math.max(0, options.initialSequence ?? 0);
    this.baseBackoffMs = Math.max(250, options.baseBackoffMs ?? 1_000);
    this.maxBackoffMs = Math.max(this.baseBackoffMs, options.maxBackoffMs ?? 15_000);
  }

  getLastSeenSequence(): number {
    return this.lastSeenSequence;
  }

  getState(): StreamConnectionState {
    return this.state;
  }

  advanceCursor(sequence: number): void {
    if (Number.isFinite(sequence) && sequence > this.lastSeenSequence) {
      this.lastSeenSequence = sequence;
    }
  }

  markEventSeen(eventId: string): void {
    if (!eventId || this.seenEventIds.has(eventId)) return;
    this.seenEventIds.add(eventId);
    this.seenOrder.push(eventId);
    while (this.seenOrder.length > MAX_SEEN_EVENT_IDS) {
      const oldest = this.seenOrder.shift();
      if (oldest) this.seenEventIds.delete(oldest);
    }
  }

  connect(): void {
    if (this.closed) return;
    this.clearReconnectTimer();
    void this.openStream(false);
  }

  disconnect(): void {
    this.closed = true;
    this.clearReconnectTimer();
    if (this.abortController) {
      this.abortController.abort();
      this.abortController = null;
    }
    this.setState("closed");
  }

  private setState(next: StreamConnectionState): void {
    this.state = next;
    this.options.onStateChange?.(next, {
      attempt: this.reconnectAttempt,
      lastSequence: this.lastSeenSequence,
    });
  }

  private clearReconnectTimer(): void {
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
  }

  private async runFullReload(stateDuringReload: StreamConnectionState): Promise<void> {
    if (this.reloadInFlight) {
      await this.reloadInFlight;
      return;
    }
    this.setState(stateDuringReload);
    this.reloadInFlight = (async () => {
      try {
        const authoritativeSequence = await this.options.onFullReload();
        if (typeof authoritativeSequence === "number") {
          this.advanceCursor(authoritativeSequence);
        }
      } finally {
        this.reloadInFlight = null;
      }
    })();
    await this.reloadInFlight;
  }

  private async openStream(isReconnect: boolean): Promise<void> {
    if (this.closed) return;

    if (this.abortController) {
      this.abortController.abort();
    }
    const controller = new AbortController();
    this.abortController = controller;

    try {
      if (isReconnect) {
        // Hydrate authoritative state and catch up any missed replay events first
        await this.runFullReload("reconnecting");
        if (this.closed || controller.signal.aborted) return;
        await this.catchUpViaReplay();
        if (this.closed || controller.signal.aborted) return;
      } else {
        this.setState("connecting");
      }

      const token = getStoredAccessToken();
      const headers = new Headers({
        Accept: "text/event-stream",
        "Cache-Control": "no-cache",
      });
      if (token) {
        headers.set("Authorization", `Bearer ${token}`);
      }

      const streamUrl = `${webEnv.apiBaseUrl}/api/v1/workspaces/${encodeURIComponent(
        this.options.workspaceId
      )}/ai/sessions/${encodeURIComponent(
        this.options.sessionId
      )}/events/stream?after=${encodeURIComponent(String(this.lastSeenSequence))}`;

      const response = await fetch(streamUrl, {
        method: "GET",
        headers,
        credentials: "include",
        signal: controller.signal,
      });

      if (!response.ok) {
        if (response.status === 401 || response.status === 403 || response.status === 404) {
          throw new ApiClientError(
            `SSE stream rejected with status ${response.status}`,
            response.status,
            `HTTP_${response.status}`
          );
        }
        throw new Error(`SSE stream returned HTTP ${response.status}`);
      }

      if (!response.body) {
        throw new Error("SSE response did not include a readable body stream.");
      }

      this.reconnectAttempt = 0;
      this.setState("live");

      const reader = response.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";

      while (!this.closed) {
        const { done, value } = await reader.read();
        if (done) {
          // Graceful server stream EOF — mark synced then schedule seamless reconnect
          this.setState("synced");
          break;
        }
        if (value) {
          buffer += decoder.decode(value, { stream: true });
          const { frames, remainder } = extractSseFrames(buffer);
          buffer = remainder;
          for (const frame of frames) {
            const gapTriggered = await this.handleFrame(frame);
            if (gapTriggered) {
              controller.abort();
              break;
            }
          }
        }
      }

      if (!this.closed) {
        this.scheduleReconnect();
      }
    } catch (err) {
      if (this.closed) return;
      if (err instanceof DOMException && err.name === "AbortError") {
        // Intentional abort (e.g. gap reload or disconnect)
        return;
      }
      const errorObj = err instanceof Error ? err : new Error(String(err));
      this.options.onError?.(errorObj);
      if (err instanceof ApiClientError && (err.status === 401 || err.status === 403)) {
        this.setState("closed");
        return;
      }
      this.scheduleReconnect();
    }
  }

  private async catchUpViaReplay(): Promise<void> {
    try {
      const replay = await aiRuntimeClient.replayEvents(
        this.options.workspaceId,
        this.options.sessionId,
        this.lastSeenSequence
      );
      if (replay.has_gap) {
        this.options.onGapDetected?.({
          expectedSequence: this.lastSeenSequence + 1,
          receivedSequence: replay.last_sequence,
        });
        await this.runFullReload("gap_reloading");
      }
      for (const evt of replay.events) {
        this.deliverEvent(evt);
      }
      this.advanceCursor(replay.last_sequence);
    } catch {
      // Replay failure will be retried on next reconnect cycle
    }
  }

  private async handleFrame(frame: ParsedSseFrame): Promise<boolean> {
    const trimmed = frame.data.trim();
    if (!trimmed) return false;

    let parsed: AiEventRecord;
    try {
      parsed = JSON.parse(trimmed) as AiEventRecord;
    } catch {
      return false;
    }

    const seqFromId = frame.id ? Number(frame.id) : NaN;
    const sequence =
      typeof parsed.sequence === "number" && parsed.sequence > 0
        ? parsed.sequence
        : Number.isFinite(seqFromId)
          ? seqFromId
          : this.lastSeenSequence;

    const normalizedEvent: AiEventRecord = {
      ...parsed,
      sequence,
      event_id: parsed.event_id || parsed.id || `seq-${sequence}`,
    };

    // Detect sequence gap when cursor is already initialized
    if (this.lastSeenSequence > 0 && normalizedEvent.sequence > this.lastSeenSequence + 1) {
      this.options.onGapDetected?.({
        expectedSequence: this.lastSeenSequence + 1,
        receivedSequence: normalizedEvent.sequence,
      });
      await this.runFullReload("gap_reloading");
      this.deliverEvent(normalizedEvent);
      // Re-open stream from the fresh authoritative cursor
      this.scheduleReconnect(150);
      return true;
    }

    this.deliverEvent(normalizedEvent);
    return false;
  }

  private deliverEvent(event: AiEventRecord): void {
    if (event.event_id && this.seenEventIds.has(event.event_id)) {
      this.advanceCursor(event.sequence);
      return;
    }
    this.markEventSeen(event.event_id);
    this.advanceCursor(event.sequence);
    this.options.onEvent(event);
  }

  private scheduleReconnect(explicitDelayMs?: number): void {
    if (this.closed) return;
    this.clearReconnectTimer();
    this.reconnectAttempt += 1;
    const expDelay = Math.min(
      this.maxBackoffMs,
      this.baseBackoffMs * Math.pow(2, Math.min(this.reconnectAttempt - 1, 5))
    );
    const jitter = Math.floor(Math.random() * 350);
    const delayMs = explicitDelayMs ?? expDelay + jitter;

    this.setState("reconnecting");
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      void this.openStream(true);
    }, delayMs);
  }
}

function extractSseFrames(input: string): { frames: ParsedSseFrame[]; remainder: string } {
  const normalized = input.replace(/\r\n/g, "\n");
  const blocks = normalized.split("\n\n");
  const remainder = blocks.pop() ?? "";
  const frames: ParsedSseFrame[] = [];

  for (const block of blocks) {
    if (!block.trim()) continue;
    let id: string | null = null;
    let event: string | null = null;
    const dataLines: string[] = [];

    for (const rawLine of block.split("\n")) {
      if (!rawLine || rawLine.startsWith(":")) {
        continue;
      }
      const colonIdx = rawLine.indexOf(":");
      const field = colonIdx === -1 ? rawLine : rawLine.slice(0, colonIdx);
      let value = colonIdx === -1 ? "" : rawLine.slice(colonIdx + 1);
      if (value.startsWith(" ")) {
        value = value.slice(1);
      }

      if (field === "id") {
        id = value;
      } else if (field === "event") {
        event = value;
      } else if (field === "data") {
        dataLines.push(value);
      }
    }

    if (dataLines.length > 0) {
      frames.push({
        id,
        event,
        data: dataLines.join("\n"),
      });
    }
  }

  return { frames, remainder };
}
