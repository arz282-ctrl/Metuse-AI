import {
  assertNotCancelled,
  createHook,
  WorkflowCancelledError,
  WORKFLOW_CONTRACT_VERSION,
  type AiSessionStatus,
  type BlobRef,
  type MetuseSessionWorkflowInput,
  type MetuseSessionWorkflowOutput,
  type SessionTurnSignal,
  type WorkflowRunContext,
} from "./contracts";
import { delegateSpecialistWorkflow } from "./delegate_specialist";
import { executeTurnWorkflow } from "./execute_turn";
import { persistEventStep } from "./steps/persist_event";

export function sessionSignalHookToken(
  workspaceId: string,
  sessionId: string,
  stepIndex: number
): string {
  return `metuse:session:${workspaceId}:${sessionId}:signal:${stepIndex}`;
}

/**
 * Top-level durable session orchestrator (`"use workflow"` pattern).
 *
 * Manages multi-turn execution, specialist delegations, interrupt/resume signals,
 * and context compaction boundaries for a tenant-scoped Metuse AI session while
 * keeping workflow state strictly bounded to small references (`BlobRef` + IDs).
 */
export async function metuseSessionWorkflow(
  ctx: WorkflowRunContext,
  input: MetuseSessionWorkflowInput
): Promise<MetuseSessionWorkflowOutput> {
  const sessionCtx: WorkflowRunContext = {
    ...ctx,
    trace: {
      ...ctx.trace,
      session_id: input.sessionId,
      run_id: ctx.runId,
    },
  };

  const runRef = {
    provider: "vercel_workflows",
    external_id: ctx.runId,
    version: WORKFLOW_CONTRACT_VERSION,
  } as const;

  const maxTurns = Math.max(1, input.maxTurns ?? 64);
  const completedTurnIds: string[] = [];
  const artifactBlobRefs: BlobRef[] = [];
  let lastSequence = 0;
  let finalStatus: AiSessionStatus = "active";

  const recordSequence = (seq: number) => {
    if (seq > lastSequence) lastSequence = seq;
  };

  try {
    await assertNotCancelled(sessionCtx);

    const startEvt = await persistEventStep(sessionCtx, {
      sessionId: input.sessionId,
      eventType: "status_update",
      source: "workflow",
      visibility: "operator",
      idempotencyKey: `${ctx.runId}:session_workflow_started`,
      payload: {
        phase: "session_orchestrator_ready",
        persona_id: input.personaId,
        compaction_threshold_ratio: input.compactionThresholdRatio ?? 0.75,
      },
    });
    recordSequence(startEvt.sequence);

    if (input.initialTurn) {
      const firstResult = await executeTurnWorkflow(sessionCtx, input.initialTurn);
      recordSequence(firstResult.lastSequence);
      if (firstResult.status === "succeeded") {
        completedTurnIds.push(firstResult.turnId);
      }
      if (firstResult.artifactBlobRef) {
        artifactBlobRefs.push(firstResult.artifactBlobRef);
      }
      if (firstResult.status === "interrupted") {
        finalStatus = "interrupted";
      } else if (firstResult.status === "failed") {
        finalStatus = "failed";
      } else if (firstResult.status === "cancelled") {
        finalStatus = "cancelled";
      }
    }

    // Event-driven durable loop awaiting next turn, delegation, compaction, or completion signal
    for (let stepIndex = 1; stepIndex <= maxTurns; stepIndex += 1) {
      if (finalStatus === "cancelled" || finalStatus === "failed") {
        break;
      }

      await assertNotCancelled(sessionCtx);
      const token = sessionSignalHookToken(ctx.trace.workspace_id, input.sessionId, stepIndex);
      const signalHook = createHook<SessionTurnSignal>({ token }, sessionCtx.hooks);
      const signal = await signalHook.wait({ signal: sessionCtx.signal });

      if (signal.kind === "complete") {
        finalStatus = "completed";
        break;
      }

      if (signal.kind === "interrupt") {
        finalStatus = "interrupted";
        const evt = await persistEventStep(sessionCtx, {
          sessionId: input.sessionId,
          eventType: "turn_interrupted",
          source: "workflow",
          visibility: "user",
          idempotencyKey: `${ctx.runId}:session_interrupt:${stepIndex}`,
          payload: { reason: signal.reason ?? "Interrupted by operator." },
        });
        recordSequence(evt.sequence);
        continue;
      }

      if (signal.kind === "resume") {
        finalStatus = "active";
        const evt = await persistEventStep(sessionCtx, {
          sessionId: input.sessionId,
          eventType: "status_update",
          source: "workflow",
          visibility: "user",
          idempotencyKey: `${ctx.runId}:session_resume:${stepIndex}`,
          payload: {
            phase: "resumed",
            message: "Durable session resumed from latest checkpoint.",
          },
        });
        recordSequence(evt.sequence);
        if (signal.turn) {
          const resumed = await executeTurnWorkflow(sessionCtx, signal.turn);
          recordSequence(resumed.lastSequence);
          if (resumed.status === "succeeded") completedTurnIds.push(resumed.turnId);
          if (resumed.artifactBlobRef) artifactBlobRefs.push(resumed.artifactBlobRef);
        }
        continue;
      }

      if (signal.kind === "compact") {
        const evt = await persistEventStep(sessionCtx, {
          sessionId: input.sessionId,
          eventType: "context_compacted",
          source: "workflow",
          visibility: "user",
          idempotencyKey: `${ctx.runId}:session_compact:${stepIndex}`,
          payload: {
            reason: signal.reason ?? "Context window headroom threshold reached.",
          },
        });
        recordSequence(evt.sequence);
        continue;
      }

      if (signal.kind === "delegate" && signal.delegation) {
        const delegated = await delegateSpecialistWorkflow(sessionCtx, signal.delegation);
        if (delegated.artifactBlobRef) {
          artifactBlobRefs.push(delegated.artifactBlobRef);
        }
        continue;
      }

      if (signal.kind === "turn" && signal.turn) {
        finalStatus = "active";
        const turnResult = await executeTurnWorkflow(sessionCtx, signal.turn);
        recordSequence(turnResult.lastSequence);
        if (turnResult.status === "succeeded") {
          completedTurnIds.push(turnResult.turnId);
        } else if (turnResult.status === "interrupted") {
          finalStatus = "interrupted";
        } else if (turnResult.status === "failed") {
          finalStatus = "failed";
        } else if (turnResult.status === "cancelled") {
          finalStatus = "cancelled";
        }
        if (turnResult.artifactBlobRef) {
          artifactBlobRefs.push(turnResult.artifactBlobRef);
        }
      }
    }

    if (finalStatus === "active") {
      finalStatus = "completed";
    }

    return {
      sessionId: input.sessionId,
      finalStatus,
      completedTurnIds,
      artifactBlobRefs,
      lastSequence,
      runRef,
    };
  } catch (err) {
    if (err instanceof WorkflowCancelledError) {
      return {
        sessionId: input.sessionId,
        finalStatus: "cancelled",
        completedTurnIds,
        artifactBlobRefs,
        lastSequence,
        runRef,
      };
    }
    throw err;
  }
}

export const startSessionWorkflow = metuseSessionWorkflow;
