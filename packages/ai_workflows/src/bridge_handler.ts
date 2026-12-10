import { approvalHookToken } from "./await_approval";
import {
  FatalError,
  RetryableError,
  WORKFLOW_CONTRACT_VERSION,
  WorkflowHookRegistry,
  buildCorrelationHeaders,
  defaultHookRegistry,
  type AiToolScope,
  type AiTurnStatus,
  type BlobRef,
  type PlannedToolInvocationRef,
  type WorkflowRunContext,
} from "./contracts";
import { executeTurnWorkflow } from "./execute_turn";
import { noopWorkflow } from "./noop";

export interface VercelWorkflowBridgeConfig {
  readonly apiBaseUrl: string;
  readonly serviceToken: string;
  readonly deploymentId?: string;
  readonly hooks?: WorkflowHookRegistry;
  readonly fetchImpl?: typeof fetch;
}

interface StartTurnBridgeBody {
  readonly session_id: string;
  readonly workspace_id: string;
  readonly tenant_id?: string | null;
  readonly client_id?: string | null;
  readonly actor_user_id: string;
  readonly idempotency_key: string;
  readonly user_message: string;
  readonly tool_requests?: ReadonlyArray<{
    readonly tool_name: string;
    readonly arguments?: Record<string, unknown>;
    readonly idempotency_key?: string;
    readonly granted_scopes?: readonly AiToolScope[];
  }>;
  readonly runtime_kind?: string;
  readonly provider?: string;
  readonly model?: string;
  readonly capability?: string;
  readonly metadata?: Record<string, unknown>;
}

interface StagedInputResponse {
  readonly session_id: string;
  readonly turn_id: string;
  readonly prompt_blob_ref: BlobRef;
  readonly request_sha256: string;
  readonly planned_tools: readonly PlannedToolInvocationRef[];
}

interface ResolveApprovalBridgeBody {
  readonly workspace_id: string;
  readonly reviewer_user_id: string;
  readonly reviewer_role: string;
  readonly decision: "approved" | "rejected";
  readonly review_notes?: string | null;
  readonly expected_subject_sha256?: string | null;
}

function constantTimeEquals(a: string, b: string): boolean {
  if (a.length !== b.length || a.length === 0) {
    return false;
  }
  let diff = 0;
  for (let i = 0; i < a.length; i += 1) {
    diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return diff === 0;
}

function generateUuidV4(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  const hex = "0123456789abcdef";
  let out = "";
  for (let i = 0; i < 36; i += 1) {
    if (i === 8 || i === 13 || i === 18 || i === 23) {
      out += "-";
    } else if (i === 14) {
      out += "4";
    } else if (i === 19) {
      out += hex[(Math.floor(Math.random() * 16) & 0x3) | 0x8];
    } else {
      out += hex[Math.floor(Math.random() * 16)];
    }
  }
  return out;
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function buildTurnRecordJson(params: {
  turnId: string;
  sessionId: string;
  workspaceId: string;
  turnNumber: number;
  idempotencyKey: string;
  userMessage: string;
  inputSha256: string;
  status: AiTurnStatus;
  runId: string;
  provider?: string;
  model?: string;
  capability?: string;
  inputUnits?: number;
  outputUnits?: number;
  errorCode?: string | null;
  errorSummary?: string | null;
}) {
  const now = new Date().toISOString();
  return {
    id: params.turnId,
    session_id: params.sessionId,
    workspace_id: params.workspaceId,
    turn_number: params.turnNumber,
    idempotency_key: params.idempotencyKey,
    client_message: { text: params.userMessage },
    input_blob_ref: null,
    input_sha256: params.inputSha256,
    status: params.status,
    runtime_kind: "muse",
    provider: params.provider ?? "meta_muse",
    model: params.model ?? "muse-v1",
    capability: params.capability ?? "reasoning_structured_output",
    workflow_run_id: params.runId,
    attempt_count: 1,
    max_attempts: 3,
    stop_requested_at:
      params.status === "cancelled" || params.status === "interrupted" ? now : null,
    started_at: now,
    completed_at:
      params.status === "succeeded" ||
      params.status === "failed" ||
      params.status === "cancelled"
        ? now
        : null,
    last_heartbeat_at: now,
    error_code: params.errorCode ?? null,
    error_summary: params.errorSummary ?? null,
    usage: {
      input_units: params.inputUnits ?? 0,
      output_units: params.outputUnits ?? 0,
    },
    created_at: now,
    updated_at: now,
  };
}

function buildTurnExecutionResultJson(params: {
  turnRecord: ReturnType<typeof buildTurnRecordJson>;
  lastSequence: number;
  turnCount: number;
}) {
  const sessionStatus =
    params.turnRecord.status === "interrupted"
      ? "interrupted"
      : params.turnRecord.status === "waiting_approval"
        ? "waiting_approval"
        : params.turnRecord.status === "failed"
          ? "failed"
          : params.turnRecord.status === "cancelled"
            ? "cancelled"
            : "active";

  return {
    turn: params.turnRecord,
    projection: {
      session_id: params.turnRecord.session_id,
      workspace_id: params.turnRecord.workspace_id,
      status: sessionStatus,
      last_sequence: params.lastSequence,
      active_turn_id: null,
      last_checkpoint_id: null,
      turn_count: params.turnCount,
      pending_approval_ids: [],
      artifact_ids: [],
      total_input_units: params.turnRecord.usage.input_units,
      total_output_units: params.turnRecord.usage.output_units,
      total_estimated_cost_usd: "0",
    },
    events: [],
    tool_calls: [],
    pending_approval: null,
    artifacts: [],
    checkpoint: null,
  };
}

/**
 * Web-Standard HTTP handler bridging FastAPI's `VercelWorkflowExecutor` to
 * `@metuse/ai-workflows` durable executions on Vercel.
 */
export function createVercelWorkflowHandler(
  config: VercelWorkflowBridgeConfig
): (request: Request) => Promise<Response> {
  const deploymentId = config.deploymentId ?? "vercel-local";
  const hooks = config.hooks ?? defaultHookRegistry;
  const fetchFn = config.fetchImpl ?? fetch;
  const expectedToken = config.serviceToken.trim();

  const turnControllers = new Map<string, AbortController>();
  const turnRequests = new Map<string, { turnId: string; turnNumber: number; body: StartTurnBridgeBody }>();
  const sessionTurnCounts = new Map<string, number>();
  const latestTurnBySession = new Map<string, string>();

  const executeStagedTurn = async (
    turnId: string,
    turnNumber: number,
    body: StartTurnBridgeBody
  ) => {
    const runId = `vwf-${turnId}`;
    const controller = new AbortController();
    turnControllers.set(turnId, controller);
    turnRequests.set(turnId, { turnId, turnNumber, body });
    latestTurnBySession.set(body.session_id, turnId);

    const ctx: WorkflowRunContext = {
      runId,
      deploymentId,
      apiBaseUrl: config.apiBaseUrl,
      serviceToken: expectedToken,
      hooks,
      fetchImpl: fetchFn,
      signal: controller.signal,
      trace: {
        tenant_id: body.tenant_id ?? body.workspace_id,
        workspace_id: body.workspace_id,
        client_id: body.client_id ?? null,
        session_id: body.session_id,
        turn_id: turnId,
        run_id: runId,
        request_id: generateUuidV4(),
      },
    };

    try {
      const baseUrl = config.apiBaseUrl.replace(/\/+$/, "");
      const stageUrl = `${baseUrl}/api/v1/workspaces/${encodeURIComponent(
        body.workspace_id
      )}/ai/sessions/${encodeURIComponent(body.session_id)}/turns/${encodeURIComponent(
        turnId
      )}/stage-input`;

      const stageResp = await fetchFn(stageUrl, {
        method: "POST",
        headers: buildCorrelationHeaders(ctx, `${body.idempotency_key}:stage`),
        body: JSON.stringify({
          user_message: body.user_message,
          tool_requests: (body.tool_requests ?? []).map((tr, idx) => ({
            tool_call_id: generateUuidV4(),
            tool_name: tr.tool_name,
            tool_version: "1.0.0",
            requested_scope: tr.granted_scopes ?? [],
            arguments: tr.arguments ?? {},
            idempotency_key: tr.idempotency_key ?? `${body.idempotency_key}:tool:${idx}`,
          })),
          constraints: body.metadata ?? {},
        }),
        signal: controller.signal,
      });

      if (!stageResp.ok) {
        const errText = await stageResp.text().catch(() => "");
        throw new FatalError(`Failed staging turn input (HTTP ${stageResp.status}): ${errText}`, {
          httpStatus: stageResp.status,
        });
      }
      const staged = (await stageResp.json()) as StagedInputResponse;

      const wfOut = await executeTurnWorkflow(ctx, {
        sessionId: body.session_id,
        turnId,
        turnNumber,
        idempotencyKey: body.idempotency_key,
        inputBlobRef: staged.prompt_blob_ref,
        inputSha256: staged.request_sha256,
        capability: body.capability ?? "reasoning_structured_output",
        outputSchemaId: "metuse.writing_package.v1",
        promptVersion: "1.0.0",
        primaryProvider: body.provider ?? "meta_muse",
        primaryModel: body.model ?? null,
        prePlannedTools: staged.planned_tools,
      });

      const turnRecord = buildTurnRecordJson({
        turnId,
        sessionId: body.session_id,
        workspaceId: body.workspace_id,
        turnNumber,
        idempotencyKey: body.idempotency_key,
        userMessage: body.user_message,
        inputSha256: staged.request_sha256,
        status: wfOut.status,
        runId,
        provider: body.provider,
        model: body.model,
        capability: body.capability,
        inputUnits: wfOut.inputUnits,
        outputUnits: wfOut.outputUnits,
      });

      return buildTurnExecutionResultJson({
        turnRecord,
        lastSequence: wfOut.lastSequence,
        turnCount: turnNumber,
      });
    } finally {
      turnControllers.delete(turnId);
    }
  };

  return async (request: Request): Promise<Response> => {
    const authHeader = request.headers.get("Authorization") ?? "";
    const provided = authHeader.startsWith("Bearer ")
      ? authHeader.slice("Bearer ".length).trim()
      : "";
    if (!expectedToken || !constantTimeEquals(provided, expectedToken)) {
      return jsonResponse({ error: { code: "UNAUTHORIZED", message: "Invalid workflow token" } }, 401);
    }

    const url = new URL(request.url);
    const path = url.pathname.replace(/\/+$/, "");

    try {
      if (request.method === "GET" && path === "/v1/health") {
        const probe = await noopWorkflow({
          runId: `noop-${generateUuidV4()}`,
          deploymentId,
          workspaceId: "00000000-0000-0000-0000-000000000000",
        });
        return jsonResponse({
          status: probe.status,
          contract_version: WORKFLOW_CONTRACT_VERSION,
          deployment_id: probe.deploymentId,
          run_id: probe.runId,
          completed_at: probe.completedAt,
        });
      }

      if (request.method === "POST" && path === "/v1/turns") {
        const body = (await request.json()) as StartTurnBridgeBody;
        const nextCount = (sessionTurnCounts.get(body.session_id) ?? 0) + 1;
        sessionTurnCounts.set(body.session_id, nextCount);
        const turnId = generateUuidV4();
        const result = await executeStagedTurn(turnId, nextCount, body);
        return jsonResponse(result, 200);
      }

      const approvalMatch = /^\/v1\/approvals\/([^/]+)\/resolve$/.exec(path);
      if (request.method === "POST" && approvalMatch) {
        const approvalId = decodeURIComponent(approvalMatch[1]);
        const body = (await request.json()) as ResolveApprovalBridgeBody;
        const token = approvalHookToken(body.workspace_id, approvalId);
        const decidedAt = new Date().toISOString();
        hooks.resolve(token, {
          approvalId,
          decision: body.decision,
          subjectSha256: body.expected_subject_sha256 ?? "0".repeat(64),
          reviewedByUserId: body.reviewer_user_id,
          reviewNotes: body.review_notes ?? null,
          decidedAt,
        });

        const placeholderTurnId = generateUuidV4();
        const turnRecord = buildTurnRecordJson({
          turnId: placeholderTurnId,
          sessionId: placeholderTurnId,
          workspaceId: body.workspace_id,
          turnNumber: 1,
          idempotencyKey: `approval-${approvalId}`,
          userMessage: `approval:${body.decision}`,
          inputSha256: body.expected_subject_sha256 ?? "0".repeat(64),
          status: body.decision === "approved" ? "running" : "failed",
          runId: `vwf-approval-${approvalId}`,
        });
        return jsonResponse(
          buildTurnExecutionResultJson({ turnRecord, lastSequence: 0, turnCount: 1 }),
          200
        );
      }

      const turnActionMatch =
        /^\/v1\/sessions\/([^/]+)\/turns\/([^/]+)\/(interrupt|cancel|retry)$/.exec(path);
      if (request.method === "POST" && turnActionMatch) {
        const sessionId = decodeURIComponent(turnActionMatch[1]);
        const turnId = decodeURIComponent(turnActionMatch[2]);
        const action = turnActionMatch[3] as "interrupt" | "cancel" | "retry";
        const body = (await request.json().catch(() => ({}))) as {
          workspace_id: string;
          reason?: string;
        };

        if (action === "retry") {
          const cached = turnRequests.get(turnId);
          if (!cached) {
            return jsonResponse({ error: { code: "NOT_FOUND", message: "Turn not found" } }, 404);
          }
          const retried = await executeStagedTurn(turnId, cached.turnNumber, cached.body);
          return jsonResponse(retried, 200);
        }

        const active = turnControllers.get(turnId);
        if (active) {
          active.abort(body.reason ?? action);
          turnControllers.delete(turnId);
        }
        const cached = turnRequests.get(turnId);
        const turnRecord = buildTurnRecordJson({
          turnId,
          sessionId,
          workspaceId: body.workspace_id,
          turnNumber: cached?.turnNumber ?? 1,
          idempotencyKey: cached?.body.idempotency_key ?? `turn-${turnId}`,
          userMessage: cached?.body.user_message ?? action,
          inputSha256: "0".repeat(64),
          status: action === "cancel" ? "cancelled" : "interrupted",
          runId: `vwf-${turnId}`,
          errorSummary: body.reason ?? action,
        });
        return jsonResponse(turnRecord, 200);
      }

      const resumeMatch = /^\/v1\/sessions\/([^/]+)\/resume$/.exec(path);
      if (request.method === "POST" && resumeMatch) {
        const sessionId = decodeURIComponent(resumeMatch[1]);
        const latestTurnId = latestTurnBySession.get(sessionId);
        const cached = latestTurnId ? turnRequests.get(latestTurnId) : undefined;
        if (!cached) {
          return jsonResponse(
            { error: { code: "NOT_FOUND", message: "No resumable turn for session" } },
            404
          );
        }
        const resumed = await executeStagedTurn(cached.turnId, cached.turnNumber, cached.body);
        return jsonResponse(resumed, 200);
      }

      return jsonResponse({ error: { code: "NOT_FOUND", message: `Unknown route ${path}` } }, 404);
    } catch (err) {
      if (err instanceof RetryableError) {
        return jsonResponse(
          { error: { code: err.code, message: err.message, retryable: true } },
          err.httpStatus ?? 503
        );
      }
      if (err instanceof FatalError) {
        return jsonResponse(
          { error: { code: err.code, message: err.message, retryable: false } },
          err.httpStatus ?? 500
        );
      }
      return jsonResponse(
        {
          error: {
            code: "INTERNAL_ERROR",
            message: err instanceof Error ? err.message : String(err),
          },
        },
        500
      );
    }
  };
}
