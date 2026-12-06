import {
  assertNotCancelled,
  createHook,
  FatalError,
  type ApprovalHookPayload,
  type AwaitApprovalWorkflowInput,
  type AwaitApprovalWorkflowOutput,
  type WorkflowRunContext,
} from "./contracts";
import { persistEventStep } from "./steps/persist_event";

export function approvalHookToken(workspaceId: string, approvalId: string): string {
  return `metuse:approval:${workspaceId}:${approvalId}`;
}

/**
 * Durable pause-and-resume approval workflow (`"use workflow"` pattern).
 *
 * 1. Emits an `approval_requested` event and `approval_wait` checkpoint marker.
 * 2. Suspends cleanly on a deterministic Vercel Workflow hook keyed by
 *    `metuse:approval:{workspaceId}:{approvalId}` until resolved or expired.
 * 3. Strictly validates `subject_sha256` against `expectedSubjectSha256` to
 *    prevent TOCTOU drift between what was reviewed and what executes.
 * 4. Persists `approval_resolved` and returns the verified decision.
 */
export async function awaitApprovalWorkflow(
  ctx: WorkflowRunContext,
  input: AwaitApprovalWorkflowInput
): Promise<AwaitApprovalWorkflowOutput> {
  await assertNotCancelled(ctx);

  const token = approvalHookToken(ctx.trace.workspace_id, input.approvalId);
  const hook = createHook<ApprovalHookPayload>({ token }, ctx.hooks);

  await persistEventStep(ctx, {
    sessionId: input.sessionId,
    turnId: input.turnId,
    eventType: "approval_requested",
    source: "approval",
    visibility: "user",
    idempotencyKey: `${ctx.runId}:approval_requested:${input.approvalId}`,
    payload: {
      approval_id: input.approvalId,
      tool_call_id: input.toolCallId,
      approval_type: input.approvalType,
      required_permission: input.requiredPermission,
      subject_sha256: input.expectedSubjectSha256,
      expires_at: input.expiresAt,
      hook_token: token,
    },
  });

  await persistEventStep(ctx, {
    sessionId: input.sessionId,
    turnId: input.turnId,
    eventType: "checkpoint_created",
    source: "workflow",
    visibility: "operator",
    idempotencyKey: `${ctx.runId}:checkpoint:approval_wait:${input.approvalId}`,
    payload: {
      checkpoint_type: "approval_wait",
      approval_id: input.approvalId,
      subject_sha256: input.expectedSubjectSha256,
    },
  });

  const expiresMs = Date.parse(input.expiresAt);
  const remainingMs = Number.isFinite(expiresMs)
    ? Math.max(1_000, expiresMs - Date.now())
    : 3_600_000;

  let resolution: ApprovalHookPayload;
  try {
    resolution = await hook.wait({
      timeoutMs: remainingMs,
      signal: ctx.signal,
    });
  } catch (err) {
    if (err instanceof FatalError && err.code === "AI_APPROVAL_EXPIRED") {
      const expiredAt = new Date().toISOString();
      await persistEventStep(ctx, {
        sessionId: input.sessionId,
        turnId: input.turnId,
        eventType: "approval_resolved",
        source: "approval",
        visibility: "user",
        idempotencyKey: `${ctx.runId}:approval_expired:${input.approvalId}`,
        payload: {
          approval_id: input.approvalId,
          status: "expired",
          subject_sha256: input.expectedSubjectSha256,
          decided_at: expiredAt,
        },
      });
      return {
        approvalId: input.approvalId,
        status: "expired",
        subjectSha256: input.expectedSubjectSha256,
        decidedAt: expiredAt,
      };
    }
    throw err;
  }

  if (resolution.subjectSha256 !== input.expectedSubjectSha256) {
    throw new FatalError(
      `Approval subject SHA-256 mismatch for approval '${input.approvalId}': expected ${input.expectedSubjectSha256.slice(
        0,
        12
      )}, received ${resolution.subjectSha256.slice(0, 12)}.`,
      {
        code: "AI_APPROVAL_SUBJECT_MISMATCH",
        errorClass: "fatal",
        httpStatus: 409,
      }
    );
  }

  const finalStatus = resolution.decision === "approved" ? "approved" : "rejected";
  await persistEventStep(ctx, {
    sessionId: input.sessionId,
    turnId: input.turnId,
    eventType: "approval_resolved",
    source: "approval",
    visibility: "user",
    idempotencyKey: `${ctx.runId}:approval_resolved:${input.approvalId}:${finalStatus}`,
    payload: {
      approval_id: input.approvalId,
      tool_call_id: input.toolCallId,
      status: finalStatus,
      subject_sha256: resolution.subjectSha256,
      reviewed_by_user_id: resolution.reviewedByUserId ?? null,
      review_notes: resolution.reviewNotes ?? null,
      decided_at: resolution.decidedAt,
    },
  });

  return {
    approvalId: input.approvalId,
    status: finalStatus,
    subjectSha256: resolution.subjectSha256,
    reviewedByUserId: resolution.reviewedByUserId ?? null,
    reviewNotes: resolution.reviewNotes ?? null,
    decidedAt: resolution.decidedAt,
  };
}
