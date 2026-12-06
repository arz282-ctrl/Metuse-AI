import {
  assertNotCancelled,
  FatalError,
  WorkflowCancelledError,
  WORKFLOW_CONTRACT_VERSION,
  type BlobRef,
  type ExecuteTurnWorkflowInput,
  type ExecuteTurnWorkflowOutput,
  type PlannedToolInvocationRef,
  type WorkflowRunContext,
} from "./contracts";
import { awaitApprovalWorkflow } from "./await_approval";
import { executeToolStep } from "./steps/execute_tool";
import { persistEventStep } from "./steps/persist_event";
import { providerCallStep } from "./steps/provider_call";

/**
 * Durable single-turn execution workflow (`"use workflow"` pattern).
 *
 * Orchestrates:
 * 1. Turn start + turn_start checkpoint emission.
 * 2. Provider call via `providerCallStep` (passing BlobRef/SHA-256 only).
 * 3. Operational status/delta/usage event persistence (never hidden CoT).
 * 4. Sequential tool execution via `executeToolStep` with automatic
 *    `awaitApprovalWorkflow` pause/resume and exact SHA-256 verification.
 * 5. Typed artifact emission (by BlobRef) and `turn_complete` checkpointing.
 * 6. Clean cancellation (`turn_interrupted`) and fatal failure (`turn_failed`) handling.
 */
export async function executeTurnWorkflow(
  ctx: WorkflowRunContext,
  input: ExecuteTurnWorkflowInput
): Promise<ExecuteTurnWorkflowOutput> {
  const turnCtx: WorkflowRunContext = {
    ...ctx,
    trace: {
      ...ctx.trace,
      session_id: input.sessionId,
      turn_id: input.turnId,
      run_id: ctx.runId,
    },
  };

  const runRef = {
    provider: "vercel_workflows",
    external_id: ctx.runId,
    version: WORKFLOW_CONTRACT_VERSION,
  } as const;

  let lastSequence = 0;
  let totalInputUnits = 0;
  let totalOutputUnits = 0;
  let responseBlobRef: BlobRef | null = null;
  let artifactBlobRef: BlobRef | null = null;
  const completedToolCallIds: string[] = [];

  const emit = async (
    eventType: Parameters<typeof persistEventStep>[1]["eventType"],
    source: Parameters<typeof persistEventStep>[1]["source"],
    visibility: Parameters<typeof persistEventStep>[1]["visibility"],
    stepSuffix: string,
    payload: Record<string, unknown>,
    payloadBlobRef?: BlobRef | null
  ) => {
    const res = await persistEventStep(turnCtx, {
      sessionId: input.sessionId,
      turnId: input.turnId,
      eventType,
      source,
      visibility,
      idempotencyKey: `${input.idempotencyKey}:${stepSuffix}`,
      payload,
      payloadBlobRef: payloadBlobRef ?? null,
    });
    if (res.sequence > lastSequence) {
      lastSequence = res.sequence;
    }
    return res;
  };

  try {
    await assertNotCancelled(turnCtx);

    await emit("turn_started", "workflow", "user", "turn_started", {
      turn_number: input.turnNumber,
      capability: input.capability,
      input_sha256: input.inputSha256,
    });

    await emit("status_update", "workflow", "user", "status_provider", {
      phase: "calling_provider",
      message: `Routing turn #${input.turnNumber} through Metuse AI provider gateway`,
    });

    const providerResult = await providerCallStep(turnCtx, {
      sessionId: input.sessionId,
      turnId: input.turnId,
      capability: input.capability,
      outputSchemaId: input.outputSchemaId,
      promptVersion: input.promptVersion ?? "v1",
      promptBlobRef: input.inputBlobRef,
      requestSha256: input.inputSha256,
      idempotencyKey: `${input.idempotencyKey}:provider`,
      primaryProvider: input.primaryProvider,
      primaryModel: input.primaryModel,
    });

    responseBlobRef = providerResult.responseBlobRef;
    totalInputUnits += providerResult.inputUnits;
    totalOutputUnits += providerResult.outputUnits;

    await emit("usage_recorded", "provider", "operator", "usage_recorded", {
      provider: providerResult.provider,
      model: providerResult.model,
      capability: providerResult.capability,
      input_units: providerResult.inputUnits,
      output_units: providerResult.outputUnits,
      estimated_cost_usd: providerResult.estimatedCostUsd,
      latency_ms: providerResult.latencyMs,
    });

    if (providerResult.assistantSummary) {
      await emit("text_delta", "provider", "user", "text_delta_summary", {
        delta: providerResult.assistantSummary,
        final: true,
      });
    }

    const plannedTools: readonly PlannedToolInvocationRef[] = [
      ...(input.prePlannedTools ?? []),
      ...providerResult.plannedTools,
    ];

    for (let idx = 0; idx < plannedTools.length; idx += 1) {
      await assertNotCancelled(turnCtx);
      const planned = plannedTools[idx];

      await emit(
        "tool_requested",
        "workflow",
        "user",
        `tool_requested:${planned.toolCallId}`,
        {
          tool_call_id: planned.toolCallId,
          tool_name: planned.toolName,
          tool_version: planned.toolVersion,
          requested_scope: planned.requestedScope,
          input_sha256: planned.inputSha256,
        },
        planned.inputBlobRef
      );

      await emit("tool_started", "tool", "user", `tool_started:${planned.toolCallId}`, {
        tool_call_id: planned.toolCallId,
        tool_name: planned.toolName,
      });

      let toolOutcome = await executeToolStep(turnCtx, {
        sessionId: input.sessionId,
        turnId: input.turnId,
        toolCallId: planned.toolCallId,
        toolName: planned.toolName,
        toolVersion: planned.toolVersion,
        requestedScope: planned.requestedScope,
        inputBlobRef: planned.inputBlobRef,
        inputSha256: planned.inputSha256,
        idempotencyKey: planned.idempotencyKey,
      });

      if (toolOutcome.status === "approval_required") {
        const approvalOutcome = await awaitApprovalWorkflow(turnCtx, {
          sessionId: input.sessionId,
          turnId: input.turnId,
          toolCallId: planned.toolCallId,
          approvalId: toolOutcome.approvalId,
          approvalType: toolOutcome.approvalType,
          requiredPermission: toolOutcome.requiredPermission,
          expectedSubjectSha256: toolOutcome.subjectSha256,
          expiresAt: toolOutcome.expiresAt,
        });

        if (approvalOutcome.status !== "approved") {
          await emit("tool_completed", "tool", "user", `tool_denied:${planned.toolCallId}`, {
            tool_call_id: planned.toolCallId,
            tool_name: planned.toolName,
            status: approvalOutcome.status === "expired" ? "cancelled" : "denied",
            approval_id: approvalOutcome.approvalId,
            reason:
              approvalOutcome.reviewNotes ??
              `Approval '${approvalOutcome.approvalId}' ended with status '${approvalOutcome.status}'.`,
          });

          return {
            turnId: input.turnId,
            status: "cancelled",
            runRef,
            responseBlobRef,
            artifactBlobRef,
            completedToolCallIds,
            pendingApprovalId: null,
            lastSequence,
            inputUnits: totalInputUnits,
            outputUnits: totalOutputUnits,
          };
        }

        // Re-execute the exact approved subject hash with deterministic approved idempotency key
        toolOutcome = await executeToolStep(turnCtx, {
          sessionId: input.sessionId,
          turnId: input.turnId,
          toolCallId: planned.toolCallId,
          toolName: planned.toolName,
          toolVersion: planned.toolVersion,
          requestedScope: planned.requestedScope,
          inputBlobRef: planned.inputBlobRef,
          inputSha256: planned.inputSha256,
          idempotencyKey: `${planned.idempotencyKey}:approved:${approvalOutcome.approvalId}`,
          approvalId: approvalOutcome.approvalId,
          approvedSubjectSha256: approvalOutcome.subjectSha256,
        });
      }

      if (toolOutcome.status === "succeeded") {
        completedToolCallIds.push(planned.toolCallId);
        await emit(
          "tool_completed",
          "tool",
          "user",
          `tool_completed:${planned.toolCallId}`,
          {
            tool_call_id: planned.toolCallId,
            tool_name: planned.toolName,
            status: "succeeded",
            result_sha256: toolOutcome.resultSha256,
            redacted_preview: toolOutcome.redactedPreview,
          },
          toolOutcome.resultBlobRef
        );

        await emit(
          "checkpoint_created",
          "workflow",
          "operator",
          `checkpoint:tool:${planned.toolCallId}`,
          {
            checkpoint_type: "tool_boundary",
            tool_call_id: planned.toolCallId,
            tool_index: idx,
          }
        );
      } else {
        await emit("tool_completed", "tool", "user", `tool_stopped:${planned.toolCallId}`, {
          tool_call_id: planned.toolCallId,
          tool_name: planned.toolName,
          status: toolOutcome.status,
          reason: toolOutcome.status === "approval_required" ? "Approval still pending." : toolOutcome.reason,
        });
        if (toolOutcome.status === "cancelled") {
          throw new WorkflowCancelledError(toolOutcome.reason);
        }
      }
    }

    if (providerResult.artifactRef) {
      artifactBlobRef = providerResult.artifactRef.blobRef;
      await emit(
        "artifact_emitted",
        "workflow",
        "user",
        `artifact:${providerResult.artifactRef.artifactId}`,
        {
          artifact_id: providerResult.artifactRef.artifactId,
          artifact_type: providerResult.artifactRef.artifactType,
          schema_id: providerResult.artifactRef.schemaId,
          schema_version: providerResult.artifactRef.schemaVersion,
          content_sha256: providerResult.artifactRef.contentSha256,
          status: providerResult.artifactRef.status,
        },
        providerResult.artifactRef.blobRef
      );
    }

    await emit("checkpoint_created", "workflow", "operator", "checkpoint:turn_complete", {
      checkpoint_type: "turn_complete",
      turn_number: input.turnNumber,
      response_sha256: providerResult.responseSha256,
      completed_tool_count: completedToolCallIds.length,
    });

    await emit(
      "turn_completed",
      "workflow",
      "user",
      "turn_completed",
      {
        turn_number: input.turnNumber,
        status: "succeeded",
        response_sha256: providerResult.responseSha256,
        input_units: totalInputUnits,
        output_units: totalOutputUnits,
      },
      responseBlobRef
    );

    return {
      turnId: input.turnId,
      status: "succeeded",
      runRef,
      responseBlobRef,
      artifactBlobRef,
      completedToolCallIds,
      pendingApprovalId: null,
      lastSequence,
      inputUnits: totalInputUnits,
      outputUnits: totalOutputUnits,
    };
  } catch (err) {
    if (err instanceof WorkflowCancelledError) {
      await emit("turn_interrupted", "workflow", "user", "turn_interrupted", {
        turn_number: input.turnNumber,
        reason: err.message,
      }).catch(() => undefined);

      return {
        turnId: input.turnId,
        status: "interrupted",
        runRef,
        responseBlobRef,
        artifactBlobRef,
        completedToolCallIds,
        pendingApprovalId: null,
        lastSequence,
        inputUnits: totalInputUnits,
        outputUnits: totalOutputUnits,
      };
    }

    const code = err instanceof FatalError ? err.code : "INTERNAL_ERROR";
    const summary = err instanceof Error ? err.message : String(err);
    await emit("turn_failed", "workflow", "user", "turn_failed", {
      turn_number: input.turnNumber,
      error_code: code,
      error_summary: summary,
    }).catch(() => undefined);

    return {
      turnId: input.turnId,
      status: "failed",
      runRef,
      responseBlobRef,
      artifactBlobRef,
      completedToolCallIds,
      pendingApprovalId: null,
      lastSequence,
      inputUnits: totalInputUnits,
      outputUnits: totalOutputUnits,
    };
  }
}
