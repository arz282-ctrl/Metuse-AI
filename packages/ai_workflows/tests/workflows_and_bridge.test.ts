import {
  WORKFLOW_CONTRACT_VERSION,
  WorkflowHookRegistry,
  createVercelWorkflowHandler,
  executeTurnWorkflow,
  noopWorkflow,
  startSessionWorkflow,
  type BlobRef,
  type WorkflowRunContext,
} from "../src/index";

function assert(condition: unknown, message: string): asserts condition {
  if (!condition) {
    throw new Error(`Assertion failed: ${message}`);
  }
}

const SAMPLE_SHA = "a".repeat(64);
const RESPONSE_SHA = "b".repeat(64);
const TOOL_IN_SHA = "c".repeat(64);
const TOOL_OUT_SHA = "d".repeat(64);

function makeBlobRef(key: string, sha256: string): BlobRef {
  return {
    bucket: "metuse-test",
    key,
    sha256,
    content_type: "application/json",
    size_bytes: 128,
    retention_class: "transient_payload",
    redacted_preview: { ok: true },
  };
}

async function testNoopWorkflowAndBridgeAuth(): Promise<void> {
  const noopOut = await noopWorkflow({
    runId: "run-noop-1",
    deploymentId: "dpl-1",
    workspaceId: "00000000-0000-0000-0000-000000000001",
  });
  assert(noopOut.status === "ok", "noopWorkflow should return status ok");
  assert(noopOut.contractVersion === WORKFLOW_CONTRACT_VERSION, "contract version match");

  const handler = createVercelWorkflowHandler({
    apiBaseUrl: "https://api.metuse.example",
    serviceToken: "wf-secret-token",
    deploymentId: "dpl-test-1",
  });

  const unauth = await handler(new Request("https://workflows.metuse.example/v1/health"));
  assert(unauth.status === 401, `expected 401 without token, got ${unauth.status}`);

  const authed = await handler(
    new Request("https://workflows.metuse.example/v1/health", {
      headers: { Authorization: "Bearer wf-secret-token" },
    })
  );
  assert(authed.status === 200, `expected 200 with token, got ${authed.status}`);
  const healthJson = (await authed.json()) as { status: string; deployment_id: string };
  assert(healthJson.status === "ok", "health status ok");
  assert(healthJson.deployment_id === "dpl-test-1", "deployment id propagated");
}

async function testBridgeTurnExecutionWithTransientRetry(): Promise<void> {
  const wsId = "11111111-1111-4111-8111-111111111111";
  const sessionId = "22222222-2222-4222-8222-222222222222";
  const actorId = "33333333-3333-4333-8333-333333333333";
  let providerAttempts = 0;
  let seq = 1;

  const mockFetch: typeof fetch = async (input, init) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
    if (url.endsWith("/stage-input")) {
      return new Response(
        JSON.stringify({
          session_id: sessionId,
          prompt_blob_ref: makeBlobRef(
            `workspaces/${wsId}/ai/sessions/${sessionId}/turns/${sessionId}/inputs/${SAMPLE_SHA}.json`,
            SAMPLE_SHA
          ),
          request_sha256: SAMPLE_SHA,
          planned_tools: [],
        }),
        { status: 201, headers: { "Content-Type": "application/json" } }
      );
    }
    if (url.endsWith("/provider-call")) {
      providerAttempts += 1;
      if (providerAttempts === 1) {
        return new Response(
          JSON.stringify({ error: { code: "SERVICE_UNAVAILABLE" } }),
          { status: 503, headers: { "Retry-After": "0.05" } }
        );
      }
      return new Response(
        JSON.stringify({
          provider: "meta_muse",
          model: "muse-v1",
          capability: "reasoning_structured_output",
          response_blob_ref: makeBlobRef(
            `workspaces/${wsId}/ai/sessions/${sessionId}/turns/${sessionId}/outputs/${RESPONSE_SHA}.json`,
            RESPONSE_SHA
          ),
          response_sha256: RESPONSE_SHA,
          assistant_summary: "Launch plan ready.",
          input_units: 120,
          output_units: 85,
          estimated_cost_usd: "0.002",
          latency_ms: 45,
          planned_tools: [],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    }
    if (url.endsWith("/events")) {
      seq += 1;
      const body = JSON.parse(String(init?.body ?? "{}")) as { event_type: string };
      return new Response(
        JSON.stringify({
          event_id: `00000000-0000-4000-8000-${String(seq).padStart(12, "0")}`,
          sequence: seq,
          event_type: body.event_type,
          created_at: new Date().toISOString(),
        }),
        { status: 201, headers: { "Content-Type": "application/json" } }
      );
    }
    return new Response("not found", { status: 404 });
  };

  const handler = createVercelWorkflowHandler({
    apiBaseUrl: "https://api.metuse.example",
    serviceToken: "wf-secret-token",
    deploymentId: "dpl-test-2",
    fetchImpl: mockFetch,
  });

  const turnResp = await handler(
    new Request("https://workflows.metuse.example/v1/turns", {
      method: "POST",
      headers: {
        Authorization: "Bearer wf-secret-token",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        session_id: sessionId,
        workspace_id: wsId,
        actor_user_id: actorId,
        idempotency_key: "turn-idem-1",
        user_message: "Create Q4 launch plan",
        tool_requests: [],
      }),
    })
  );
  assert(turnResp.status === 200, `expected 200 from /v1/turns, got ${turnResp.status}`);
  const result = (await turnResp.json()) as {
    turn: { status: string; idempotency_key: string };
  };
  assert(result.turn.status === "succeeded", `expected succeeded, got ${result.turn.status}`);
  assert(providerAttempts === 2, `expected 2 provider attempts after 503 retry, got ${providerAttempts}`);
}

async function testApprovalHookPauseAndExactHashResume(): Promise<void> {
  const wsId = "11111111-1111-4111-8111-111111111111";
  const sessionId = "22222222-2222-4222-8222-222222222222";
  const turnId = "44444444-4444-4444-8444-444444444444";
  const toolCallId = "55555555-5555-4555-8555-555555555555";
  const approvalId = "66666666-6666-4666-8666-666666666666";
  const subjectSha = "e".repeat(64);
  const hooks = new WorkflowHookRegistry();
  let toolExecCalls = 0;
  let seq = 0;

  const mockFetch: typeof fetch = async (input) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
    if (url.endsWith("/events")) {
      seq += 1;
      return new Response(
        JSON.stringify({ event_id: `evt-${seq}`, sequence: seq, created_at: new Date().toISOString() }),
        { status: 201 }
      );
    }
    if (url.endsWith("/provider-call")) {
      return new Response(
        JSON.stringify({
          provider: "meta_muse",
          model: "muse-v1",
          capability: "reasoning_structured_output",
          response_blob_ref: makeBlobRef("resp.json", RESPONSE_SHA),
          response_sha256: RESPONSE_SHA,
          assistant_summary: "Publishing post.",
          planned_tools: [
            {
              toolCallId,
              toolName: "publish.execute_post",
              toolVersion: "1.0.0",
              requestedScope: ["publish.execute"],
              inputBlobRef: makeBlobRef("tool-in.json", TOOL_IN_SHA),
              inputSha256: TOOL_IN_SHA,
              idempotencyKey: "tool-idem-1",
            },
          ],
        }),
        { status: 200 }
      );
    }
    if (url.endsWith(`/tool-calls/${toolCallId}/execute`)) {
      toolExecCalls += 1;
      if (toolExecCalls === 1) {
        return new Response(
          JSON.stringify({
            status: "approval_required",
            tool_call_id: toolCallId,
            approval_id: approvalId,
            approval_type: "publish",
            required_permission: "ai:approve",
            subject_sha256: subjectSha,
            expires_at: new Date(Date.now() + 60_000).toISOString(),
          }),
          { status: 200 }
        );
      }
      return new Response(
        JSON.stringify({
          status: "succeeded",
          tool_call_id: toolCallId,
          result_blob_ref: makeBlobRef("tool-out.json", TOOL_OUT_SHA),
          result_sha256: TOOL_OUT_SHA,
          redacted_preview: { status: "published" },
        }),
        { status: 200 }
      );
    }
    return new Response("not found", { status: 404 });
  };

  const handler = createVercelWorkflowHandler({
    apiBaseUrl: "https://api.metuse.example",
    serviceToken: "wf-secret-token",
    deploymentId: "dpl-test-3",
    hooks,
    fetchImpl: mockFetch,
  });

  const ctx: WorkflowRunContext = {
    runId: "wf-approval-run-1",
    deploymentId: "dpl-test-3",
    apiBaseUrl: "https://api.metuse.example",
    serviceToken: "wf-secret-token",
    hooks,
    fetchImpl: mockFetch,
    trace: {
      tenant_id: wsId,
      workspace_id: wsId,
      session_id: sessionId,
      turn_id: turnId,
      request_id: "req-1",
    },
  };

  const turnPromise = executeTurnWorkflow(ctx, {
    sessionId,
    turnId,
    turnNumber: 1,
    idempotencyKey: "turn-approval-1",
    inputBlobRef: makeBlobRef("prompt.json", SAMPLE_SHA),
    inputSha256: SAMPLE_SHA,
    capability: "reasoning_structured_output",
    outputSchemaId: "metuse.writing_package.v1",
    promptVersion: "1.0.0",
  });

  // Resolve the approval hook through the HTTP bridge endpoint
  setTimeout(() => {
    void handler(
      new Request(`https://workflows.metuse.example/v1/approvals/${approvalId}/resolve`, {
        method: "POST",
        headers: {
          Authorization: "Bearer wf-secret-token",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          workspace_id: wsId,
          reviewer_user_id: "77777777-7777-4777-8777-777777777777",
          reviewer_role: "agency_owner",
          decision: "approved",
          review_notes: "LGTM",
          expected_subject_sha256: subjectSha,
        }),
      })
    );
  }, 30);

  const completed = await turnPromise;
  assert(completed.status === "succeeded", `expected succeeded after approval, got ${completed.status}`);
  assert(completed.completedToolCallIds.includes(toolCallId), "tool call recorded completed");
  assert(toolExecCalls === 2, `expected 2 tool calls (pre + post approval), got ${toolExecCalls}`);
}

async function testStartSessionWorkflowAndCancel(): Promise<void> {
  const wsId = "11111111-1111-4111-8111-111111111111";
  const sessionId = "88888888-8888-4888-8888-888888888888";
  const hooks = new WorkflowHookRegistry();
  const controller = new AbortController();
  let seq = 0;

  const ctx: WorkflowRunContext = {
    runId: "wf-session-1",
    deploymentId: "dpl-test-4",
    apiBaseUrl: "https://api.metuse.example",
    hooks,
    signal: controller.signal,
    eventSink: {
      persistEvent: async () => {
        seq += 1;
        return { eventId: `e-${seq}`, sequence: seq, createdAt: new Date().toISOString() };
      },
    },
    trace: {
      tenant_id: wsId,
      workspace_id: wsId,
      session_id: sessionId,
      request_id: "req-session-1",
    },
  };

  const sessionPromise = startSessionWorkflow(ctx, {
    sessionId,
    personaId: "musel",
    maxTurns: 4,
  });

  setTimeout(() => controller.abort(), 20);
  const out = await sessionPromise;
  assert(out.finalStatus === "cancelled", `expected cancelled status, got ${out.finalStatus}`);
}

async function main(): Promise<void> {
  await testNoopWorkflowAndBridgeAuth();
  await testBridgeTurnExecutionWithTransientRetry();
  await testApprovalHookPauseAndExactHashResume();
  await testStartSessionWorkflowAndCancel();
  console.log("ALL_AI_WORKFLOW_TESTS_PASSED (4/4)");
}

main().catch((err) => {
  setTimeout(() => {
    throw err;
  }, 0);
});
