import { WORKFLOW_CONTRACT_VERSION } from "./contracts";

export interface NoopWorkflowInput {
  readonly runId: string;
  readonly deploymentId: string;
  readonly workspaceId: string;
}

export interface NoopWorkflowOutput {
  readonly status: "ok";
  readonly contractVersion: typeof WORKFLOW_CONTRACT_VERSION;
  readonly runId: string;
  readonly deploymentId: string;
  readonly workspaceId: string;
  readonly completedAt: string;
}

/**
 * Deterministic zero-side-effect preview/health verification workflow.
 */
export async function noopWorkflow(input: NoopWorkflowInput): Promise<NoopWorkflowOutput> {
  return {
    status: "ok",
    contractVersion: WORKFLOW_CONTRACT_VERSION,
    runId: input.runId,
    deploymentId: input.deploymentId,
    workspaceId: input.workspaceId,
    completedAt: new Date().toISOString(),
  };
}
