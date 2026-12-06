import {
  assertNotCancelled,
  type DelegateSpecialistWorkflowInput,
  type DelegateSpecialistWorkflowOutput,
  type WorkflowRunContext,
} from "./contracts";
import { executeTurnWorkflow } from "./execute_turn";
import { persistEventStep } from "./steps/persist_event";

const SPECIALIST_CAPABILITY_MAP = {
  research: "reasoning_structured_output",
  writing: "reasoning_structured_output",
  seo_aeo: "reasoning_structured_output",
  media_plan: "reasoning_structured_output",
} as const;

/**
 * Durable child-workflow specialist delegation (`"use workflow"` pattern).
 *
 * Isolates specialist execution in a child session scope while inheriting
 * tenant/workspace/client trace correlation, and returns ONLY typed artifact
 * `BlobRef` pointers back to the parent session (never hidden chain-of-thought).
 */
export async function delegateSpecialistWorkflow(
  ctx: WorkflowRunContext,
  input: DelegateSpecialistWorkflowInput
): Promise<DelegateSpecialistWorkflowOutput> {
  await assertNotCancelled(ctx);

  await persistEventStep(ctx, {
    sessionId: input.parentSessionId,
    turnId: input.parentTurnId,
    eventType: "status_update",
    source: "workflow",
    visibility: "user",
    idempotencyKey: `${input.idempotencyKey}:parent_dispatch`,
    payload: {
      phase: "delegating_specialist",
      task_type: input.taskType,
      skill_id: input.skillId,
      child_session_id: input.childSessionId,
      child_turn_id: input.childTurnId,
      output_schema_id: input.outputSchemaId,
      message: `Delegating ${input.taskType} specialist (${input.skillId})`,
    },
  });

  const childCtx: WorkflowRunContext = {
    ...ctx,
    runId: `${ctx.runId}:specialist:${input.taskType}:${input.childTurnId}`,
    trace: {
      ...ctx.trace,
      session_id: input.childSessionId,
      turn_id: input.childTurnId,
      run_id: `${ctx.runId}:specialist:${input.taskType}:${input.childTurnId}`,
    },
  };

  const childResult = await executeTurnWorkflow(childCtx, {
    sessionId: input.childSessionId,
    turnId: input.childTurnId,
    turnNumber: 1,
    idempotencyKey: `${input.idempotencyKey}:child_turn`,
    inputBlobRef: input.inputBlobRef,
    inputSha256: input.inputSha256,
    capability: SPECIALIST_CAPABILITY_MAP[input.taskType],
    outputSchemaId: input.outputSchemaId,
    promptVersion: input.skillId,
  });

  const artifactBlob = childResult.artifactBlobRef ?? childResult.responseBlobRef ?? null;

  await persistEventStep(ctx, {
    sessionId: input.parentSessionId,
    turnId: input.parentTurnId,
    eventType: "artifact_emitted",
    source: "workflow",
    visibility: "user",
    idempotencyKey: `${input.idempotencyKey}:parent_artifact`,
    payload: {
      delegated_task_type: input.taskType,
      skill_id: input.skillId,
      child_session_id: input.childSessionId,
      child_turn_id: input.childTurnId,
      child_status: childResult.status,
      schema_id: input.outputSchemaId,
      content_sha256: artifactBlob?.sha256 ?? null,
    },
    payloadBlobRef: artifactBlob,
  });

  return {
    childSessionId: input.childSessionId,
    childTurnId: input.childTurnId,
    taskType: input.taskType,
    status: childResult.status,
    artifactBlobRef: artifactBlob,
    artifactSha256: artifactBlob?.sha256 ?? null,
    inputUnits: childResult.inputUnits,
    outputUnits: childResult.outputUnits,
  };
}
