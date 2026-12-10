"use client";

import React, {
  Suspense,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import {
  Activity,
  AlertTriangle,
  Bot,
  CheckCircle2,
  Clock,
  Cpu,
  Download,
  FileJson,
  GitCommitHorizontal,
  Layers,
  Loader2,
  PauseCircle,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Wrench,
  XCircle,
} from "lucide-react";
import { useAuth } from "@/lib/auth-context";
import { ApiClientError, apiClient } from "@/lib/api-client";
import {
  AiEventStreamClient,
  aiRuntimeClient,
  generateIdempotencyKey,
  type AiApprovalRecord,
  type AiArtifactRecord,
  type AiCheckpointRecord,
  type AiEventRecord,
  type AiSessionDetailResponse,
  type AiSessionRecord,
  type AiToolCallRecord,
  type AiTurnRecord,
  type ContextReading,
  type StreamConnectionState,
} from "@/lib/ai-runtime-client";
import type { ClientRecord, WorkerTaskType } from "@/lib/types";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input, Label } from "@/components/ui/input";
import { Alert, Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

// --- Constants & Pure Helpers ---

const PERSONA_OPTIONS = [
  { value: "musel", label: "Musel Orchestrator (General)" },
  { value: "research", label: "Research Specialist" },
  { value: "writing", label: "Copy & Scripts Specialist" },
  { value: "seo_aeo", label: "SEO & AEO Specialist" },
  { value: "media_plan", label: "Media Plan Specialist" },
] as const;

const TASK_TYPE_OPTIONS: { value: "" | WorkerTaskType; label: string }[] = [
  { value: "", label: "Auto / Orchestrated Turn" },
  { value: "research", label: "Research Report" },
  { value: "writing", label: "Copy & Scripts" },
  { value: "seo_aeo", label: "SEO & AEO Passages" },
  { value: "media_plan", label: "Media Plan & Storyboard" },
];

function shortHash(hash: string | null | undefined, head = 10, tail = 6): string {
  if (!hash) return "—";
  if (hash.length <= head + tail + 1) return hash;
  return `${hash.slice(0, head)}…${hash.slice(-tail)}`;
}

function formatTimestamp(iso: string | null | undefined): string {
  if (!iso) return "—";
  const parsed = Date.parse(iso);
  if (!Number.isFinite(parsed)) return iso;
  return new Date(parsed).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function formatCountdown(expiresAt: string, nowMs: number): {
  label: string;
  expired: boolean;
  urgent: boolean;
} {
  const target = Date.parse(expiresAt);
  if (!Number.isFinite(target)) {
    return { label: "Unknown TTL", expired: false, urgent: false };
  }
  const diffSec = Math.floor((target - nowMs) / 1000);
  if (diffSec <= 0) {
    return { label: "Expired", expired: true, urgent: true };
  }
  const hrs = Math.floor(diffSec / 3600);
  const mins = Math.floor((diffSec % 3600) / 60);
  const secs = diffSec % 60;
  const label =
    hrs > 0
      ? `${hrs}h ${String(mins).padStart(2, "0")}m ${String(secs).padStart(2, "0")}s`
      : `${mins}m ${String(secs).padStart(2, "0")}s`;
  return { label, expired: false, urgent: diffSec < 300 };
}

function extractUserPrompt(turn: AiTurnRecord): string {
  const msg = turn.client_message;
  if (typeof msg.message === "string" && msg.message.trim()) return msg.message;
  if (typeof msg.prompt === "string" && msg.prompt.trim()) return msg.prompt;
  if (typeof msg.topic === "string" && msg.topic.trim()) return msg.topic;
  if (typeof msg.text === "string" && msg.text.trim()) return msg.text;
  return `Turn #${turn.turn_number}`;
}

function statusPillClass(status: string): string {
  switch (status) {
    case "active":
    case "succeeded":
    case "approved":
    case "validated":
    case "completed":
      return "border-emerald-500/35 bg-emerald-500/12 text-emerald-800";
    case "waiting_approval":
    case "pending":
    case "needs_review":
    case "interrupted":
      return "border-amber-500/40 bg-amber-500/15 text-amber-900";
    case "running":
    case "queued":
    case "requested":
    case "draft":
      return "border-indigo-500/35 bg-indigo-500/12 text-indigo-800";
    case "failed":
    case "rejected":
    case "denied":
    case "expired":
    case "cancelled":
      return "border-red-500/35 bg-red-500/12 text-red-800";
    default:
      return "border-border bg-muted/60 text-muted-foreground";
  }
}

function connectionMeta(state: StreamConnectionState): {
  label: string;
  pillClass: string;
  dotClass: string;
  pulse: boolean;
} {
  switch (state) {
    case "live":
      return {
        label: "Live",
        pillClass: "border-emerald-500/35 bg-emerald-500/12 text-emerald-800",
        dotClass: "bg-emerald-500",
        pulse: true,
      };
    case "synced":
      return {
        label: "Synced",
        pillClass: "border-indigo-500/35 bg-indigo-500/12 text-indigo-800",
        dotClass: "bg-indigo-500",
        pulse: false,
      };
    case "reconnecting":
      return {
        label: "Reconnecting",
        pillClass: "border-amber-500/40 bg-amber-500/15 text-amber-900",
        dotClass: "bg-amber-500",
        pulse: true,
      };
    case "gap_reloading":
      return {
        label: "Gap Reloading",
        pillClass: "border-amber-500/40 bg-amber-500/15 text-amber-900",
        dotClass: "bg-amber-500",
        pulse: true,
      };
    case "connecting":
      return {
        label: "Connecting",
        pillClass: "border-indigo-500/30 bg-indigo-500/10 text-indigo-800",
        dotClass: "bg-indigo-400",
        pulse: true,
      };
    default:
      return {
        label: "Idle",
        pillClass: "border-border bg-muted/60 text-muted-foreground",
        dotClass: "bg-muted-foreground",
        pulse: false,
      };
  }
}

function mergeEventsById(
  existing: AiEventRecord[],
  incoming: AiEventRecord[]
): AiEventRecord[] {
  if (incoming.length === 0) return existing;
  const byId = new Map<string, AiEventRecord>();
  for (const evt of existing) {
    byId.set(evt.event_id || evt.id, evt);
  }
  for (const evt of incoming) {
    // Never surface hidden internal chain-of-thought events in user UI
    if (evt.visibility === "internal") continue;
    byId.set(evt.event_id || evt.id, evt);
  }
  return Array.from(byId.values()).sort((a, b) => a.sequence - b.sequence);
}

function triggerArtifactDownload(artifact: AiArtifactRecord): void {
  const payload = artifact.data ?? {
    artifact_id: artifact.id,
    artifact_type: artifact.artifact_type,
    schema_id: artifact.schema_id,
    schema_version: artifact.schema_version,
    blob_ref: artifact.blob_ref,
    content_sha256: artifact.content_sha256,
    status: artifact.status,
  };
  const blob = new Blob([JSON.stringify(payload, null, 2)], {
    type: "application/json;charset=utf-8",
  });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `${artifact.artifact_type}-${artifact.id.slice(0, 8)}.json`;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  URL.revokeObjectURL(url);
}

// --- Interactive Sub-Cards ---

function ToolCallCard({
  toolCall,
  cancelling,
  onCancel,
}: {
  toolCall: AiToolCallRecord;
  cancelling: boolean;
  onCancel: (toolCallId: string) => void;
}) {
  const canCancel = toolCall.status === "requested" || toolCall.status === "running";

  return (
    <div
      className="rounded-lg border border-border bg-muted/30 p-3.5 text-sm"
      role="region"
      aria-label={`Tool call ${toolCall.tool_name}`}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-md bg-indigo-500/12 text-indigo-700">
            <Wrench className="h-3.5 w-3.5" aria-hidden="true" />
          </div>
          <div>
            <p className="font-semibold text-foreground">
              {toolCall.tool_name}{" "}
              <span className="font-mono text-[11px] font-normal text-muted-foreground">
                v{toolCall.tool_version}
              </span>
            </p>
            <p className="font-mono text-[11px] text-muted-foreground" title={toolCall.idempotency_key}>
              idem: {shortHash(toolCall.idempotency_key, 14, 6)}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <Badge variant="outline" className={cn("capitalize", statusPillClass(toolCall.status))}>
            {toolCall.status}
          </Badge>
          {canCancel && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={cancelling}
              onClick={() => onCancel(toolCall.id)}
              className="h-7 px-2 text-xs text-red-700 hover:bg-red-500/10 hover:text-red-800"
            >
              {cancelling ? (
                <Loader2 className="h-3 w-3 animate-spin motion-reduce:animate-none" />
              ) : (
                <XCircle className="h-3 w-3" />
              )}
              Cancel
            </Button>
          )}
        </div>
      </div>

      {toolCall.requested_scope.length > 0 && (
        <div className="mt-2.5 flex flex-wrap gap-1.5" aria-label="Requested tool scopes">
          {toolCall.requested_scope.map((scope) => (
            <span
              key={scope}
              className="rounded border border-border bg-card px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground"
            >
              {scope}
            </span>
          ))}
        </div>
      )}

      {toolCall.result_preview && Object.keys(toolCall.result_preview).length > 0 && (
        <details className="mt-2.5 rounded-md border border-border bg-card">
          <summary className="cursor-pointer px-2.5 py-1.5 text-xs font-medium text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
            Redacted result preview
          </summary>
          <pre className="max-h-48 overflow-auto border-t border-border p-2.5 font-mono text-[11px] text-foreground">
            {JSON.stringify(toolCall.result_preview, null, 2)}
          </pre>
        </details>
      )}
    </div>
  );
}

function ApprovalCard({
  approval,
  nowMs,
  busy,
  onResolve,
}: {
  approval: AiApprovalRecord;
  nowMs: number;
  busy: boolean;
  onResolve: (
    approval: AiApprovalRecord,
    decision: "approved" | "rejected",
    notes: string
  ) => void;
}) {
  const [notes, setNotes] = useState(approval.review_notes ?? "");
  const isPending = approval.status === "pending";
  const countdown = formatCountdown(approval.expires_at, nowMs);

  return (
    <div
      className={cn(
        "rounded-lg border p-4 text-sm transition-colors motion-reduce:transition-none",
        isPending
          ? "border-amber-500/45 bg-amber-500/8 shadow-xs"
          : "border-border bg-card"
      )}
      role="region"
      aria-label={`Approval gate for ${approval.approval_type}`}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex items-center gap-2">
          <div
            className={cn(
              "flex h-7 w-7 items-center justify-center rounded-md",
              isPending
                ? "bg-amber-500/20 text-amber-900"
                : "bg-muted text-muted-foreground"
            )}
          >
            <ShieldAlert className="h-4 w-4" aria-hidden="true" />
          </div>
          <div>
            <p className="font-semibold capitalize text-foreground">
              {approval.approval_type.replace(/_/g, " ")} Approval
            </p>
            <p className="text-xs text-muted-foreground">
              Permission: <span className="font-mono">{approval.required_permission}</span>
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {isPending && (
            <span
              className={cn(
                "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 font-mono text-[11px]",
                countdown.urgent
                  ? "border-red-500/40 bg-red-500/12 text-red-800"
                  : "border-amber-500/40 bg-card text-amber-900"
              )}
            >
              <Clock className="h-3 w-3" aria-hidden="true" />
              {countdown.label}
            </span>
          )}
          <Badge variant="outline" className={cn("capitalize", statusPillClass(approval.status))}>
            {approval.status}
          </Badge>
        </div>
      </div>

      <div className="mt-3 rounded-md border border-border bg-card/90 px-2.5 py-2 font-mono text-[11px]">
        <span className="text-muted-foreground">subject_sha256: </span>
        <span className="font-medium text-foreground" title={approval.subject_sha256}>
          {shortHash(approval.subject_sha256, 16, 10)}
        </span>
      </div>

      {Object.keys(approval.scope).length > 0 && (
        <details className="mt-2 rounded-md border border-border bg-card">
          <summary className="cursor-pointer px-2.5 py-1.5 text-xs font-medium text-muted-foreground hover:text-foreground">
            Inspect approval scope payload
          </summary>
          <pre className="max-h-40 overflow-auto border-t border-border p-2.5 font-mono text-[11px] text-foreground">
            {JSON.stringify(approval.scope, null, 2)}
          </pre>
        </details>
      )}

      {isPending ? (
        <div className="mt-3 space-y-2.5">
          <div className="space-y-1">
            <Label htmlFor={`approval-notes-${approval.id}`}>Review Notes (optional)</Label>
            <Input
              id={`approval-notes-${approval.id}`}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Document why this exact subject hash is approved or rejected"
              disabled={busy}
            />
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              size="sm"
              disabled={busy || countdown.expired}
              onClick={() => onResolve(approval, "approved", notes)}
              className="bg-emerald-600 text-white hover:bg-emerald-700"
            >
              {busy ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none" />
              ) : (
                <CheckCircle2 className="h-3.5 w-3.5" />
              )}
              Approve Exact Hash
            </Button>
            <Button
              type="button"
              size="sm"
              variant="destructive"
              disabled={busy}
              onClick={() => onResolve(approval, "rejected", notes)}
            >
              <XCircle className="h-3.5 w-3.5" />
              Reject
            </Button>
          </div>
        </div>
      ) : (
        approval.review_notes && (
          <p className="mt-2.5 text-xs text-muted-foreground">
            Review notes: <span className="text-foreground">{approval.review_notes}</span>
          </p>
        )
      )}
    </div>
  );
}

function ArtifactCard({ artifact }: { artifact: AiArtifactRecord }) {
  return (
    <div
      className="rounded-lg border border-border bg-card p-3.5 text-sm shadow-2xs"
      role="region"
      aria-label={`Artifact ${artifact.artifact_type}`}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-md bg-emerald-500/12 text-emerald-700">
            <FileJson className="h-3.5 w-3.5" aria-hidden="true" />
          </div>
          <div>
            <p className="font-semibold text-foreground">{artifact.artifact_type}</p>
            <p className="font-mono text-[11px] text-muted-foreground">
              {artifact.schema_id}@{artifact.schema_version} · sha256:{" "}
              {shortHash(artifact.content_sha256, 10, 6)}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <Badge variant="outline" className={cn("capitalize", statusPillClass(artifact.status))}>
            {artifact.status.replace(/_/g, " ")}
          </Badge>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => triggerArtifactDownload(artifact)}
            className="h-7 px-2.5 text-xs"
          >
            <Download className="h-3 w-3" />
            Download
          </Button>
        </div>
      </div>

      {artifact.data && (
        <details className="mt-2.5 rounded-md border border-border bg-muted/30">
          <summary className="cursor-pointer px-2.5 py-1.5 text-xs font-medium text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
            Structured artifact preview
          </summary>
          <pre className="max-h-64 overflow-auto border-t border-border p-3 font-mono text-[11px] text-foreground">
            {JSON.stringify(artifact.data, null, 2)}
          </pre>
        </details>
      )}
    </div>
  );
}

// --- Main Durable AI Runtime Console ---

function AiRuntimeConsole() {
  const { activeWorkspace } = useAuth();
  const router = useRouter();
  const searchParams = useSearchParams();
  const urlSessionId = searchParams.get("sessionId");

  const [clients, setClients] = useState<ClientRecord[]>([]);
  const [sessions, setSessions] = useState<AiSessionRecord[]>([]);
  const [selectedSessionId, setSelectedSessionId] = useState<string | null>(urlSessionId);
  const [detail, setDetail] = useState<AiSessionDetailResponse | null>(null);
  const [checkpoints, setCheckpoints] = useState<AiCheckpointRecord[]>([]);
  const [events, setEvents] = useState<AiEventRecord[]>([]);

  const [streamState, setStreamState] = useState<StreamConnectionState>("idle");
  const [cursorSequence, setCursorSequence] = useState(0);
  const [gapReloadCount, setGapReloadCount] = useState(0);

  const [loadingSessions, setLoadingSessions] = useState(false);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [creatingSession, setCreatingSession] = useState(false);
  const [submittingTurn, setSubmittingTurn] = useState(false);
  const [actionBusy, setActionBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState("");

  // New session form
  const [showNewSessionForm, setShowNewSessionForm] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newPersona, setNewPersona] = useState<string>("musel");
  const [newClientId, setNewClientId] = useState<string>("");

  // Turn composer form
  const [messageInput, setMessageInput] = useState("");
  const [taskType, setTaskType] = useState<"" | WorkerTaskType>("");
  const [showToolAttach, setShowToolAttach] = useState(false);
  const [toolNameInput, setToolNameInput] = useState("");
  const [toolArgsInput, setToolArgsInput] = useState("{}");

  // Countdown tick for pending approvals
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  const streamClientRef = useRef<AiEventStreamClient | null>(null);
  const workspaceId = activeWorkspace?.workspace_id ?? null;

  const announce = useCallback((text: string) => {
    setAnnouncement(text);
  }, []);

  // Keep URL query param synchronized with selected session
  const selectSession = useCallback(
    (sessionId: string | null) => {
      setSelectedSessionId(sessionId);
      const nextUrl = sessionId ? `/ai?sessionId=${encodeURIComponent(sessionId)}` : "/ai";
      router.replace(nextUrl, { scroll: false });
    },
    [router]
  );

  // Sync if user navigates via browser back/forward
  useEffect(() => {
    if (urlSessionId && urlSessionId !== selectedSessionId) {
      setSelectedSessionId(urlSessionId);
    }
  }, [urlSessionId, selectedSessionId]);

  // Tick every second only while a pending approval exists
  const hasPendingApprovals = useMemo(
    () => (detail?.approvals ?? []).some((a) => a.status === "pending"),
    [detail?.approvals]
  );

  useEffect(() => {
    if (!hasPendingApprovals) return;
    setNowMs(Date.now());
    const interval = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(interval);
  }, [hasPendingApprovals]);

  // Load workspace sessions and clients
  const loadSessions = useCallback(async () => {
    if (!workspaceId) return;
    setLoadingSessions(true);
    setError(null);
    try {
      const [sessionList, clientList] = await Promise.all([
        aiRuntimeClient.listSessions(workspaceId),
        apiClient.listClients(workspaceId).catch(() => [] as ClientRecord[]),
      ]);
      setSessions(sessionList);
      setClients(clientList);

      setSelectedSessionId((prev) => {
        if (prev && sessionList.some((s) => s.id === prev)) return prev;
        if (urlSessionId && sessionList.some((s) => s.id === urlSessionId)) return urlSessionId;
        return sessionList[0]?.id ?? null;
      });
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Failed to load durable AI sessions for this workspace."
      );
    } finally {
      setLoadingSessions(false);
    }
  }, [workspaceId, urlSessionId]);

  useEffect(() => {
    void loadSessions();
  }, [loadSessions]);

  // Load full authoritative session detail + replay events + checkpoints
  const loadSessionDetail = useCallback(
    async (wsId: string, sessId: string, silent = false): Promise<number> => {
      if (!silent) setLoadingDetail(true);
      try {
        const [sessionDetail, replay, checkpointList] = await Promise.all([
          aiRuntimeClient.getSessionDetail(wsId, sessId),
          aiRuntimeClient.replayEvents(wsId, sessId, 0).catch(() => ({
            events: [] as AiEventRecord[],
            last_sequence: 0,
            has_gap: false,
          })),
          aiRuntimeClient.listCheckpoints(wsId, sessId).catch(() => [] as AiCheckpointRecord[]),
        ]);

        setDetail(sessionDetail);
        const mergedCheckpoints =
          checkpointList.length > 0
            ? checkpointList
            : sessionDetail.latest_checkpoint
              ? [sessionDetail.latest_checkpoint]
              : [];
        setCheckpoints(mergedCheckpoints);

        const initialEvents = mergeEventsById(
          sessionDetail.events ?? [],
          replay.events ?? []
        );
        setEvents(initialEvents);

        const maxSeq = Math.max(
          sessionDetail.session.last_sequence ?? 0,
          replay.last_sequence ?? 0,
          initialEvents.reduce((acc, item) => Math.max(acc, item.sequence), 0)
        );
        setCursorSequence(maxSeq);

        // Update session list entry in place
        setSessions((prev) =>
          prev.map((s) => (s.id === sessionDetail.session.id ? sessionDetail.session : s))
        );

        return maxSeq;
      } catch (err) {
        if (!silent) {
          setError(
            err instanceof ApiClientError ? err.message : "Failed to load session details."
          );
        }
        return 0;
      } finally {
        if (!silent) setLoadingDetail(false);
      }
    },
    []
  );

  // Connect reconnecting SSE stream whenever selected session changes
  useEffect(() => {
    if (!workspaceId || !selectedSessionId) {
      setDetail(null);
      setEvents([]);
      setCheckpoints([]);
      setStreamState("idle");
      setCursorSequence(0);
      return;
    }

    let cancelled = false;
    setGapReloadCount(0);

    const start = async () => {
      const initialSeq = await loadSessionDetail(workspaceId, selectedSessionId, false);
      if (cancelled) return;

      const client = new AiEventStreamClient({
        workspaceId,
        sessionId: selectedSessionId,
        initialSequence: initialSeq,
        onStateChange: (nextState, meta) => {
          if (cancelled) return;
          setStreamState(nextState);
          setCursorSequence((prev) => Math.max(prev, meta.lastSequence));
        },
        onGapDetected: ({ expectedSequence, receivedSequence }) => {
          if (cancelled) return;
          setGapReloadCount((count) => count + 1);
          announce(
            `Event sequence gap detected (expected #${expectedSequence}, got #${receivedSequence}). Reloading full session state.`
          );
        },
        onFullReload: async () => {
          if (cancelled) return;
          const seq = await loadSessionDetail(workspaceId, selectedSessionId, true);
          return seq;
        },
        onEvent: (evt) => {
          if (cancelled) return;
          if (evt.visibility === "internal") return;

          setEvents((prev) => mergeEventsById(prev, [evt]));
          setCursorSequence((prev) => Math.max(prev, evt.sequence));

          // Re-hydrate full detail on structural state transitions so cards stay exact
          if (
            evt.event_type === "turn_completed" ||
            evt.event_type === "turn_failed" ||
            evt.event_type === "turn_interrupted" ||
            evt.event_type === "tool_requested" ||
            evt.event_type === "tool_completed" ||
            evt.event_type === "approval_requested" ||
            evt.event_type === "approval_resolved" ||
            evt.event_type === "artifact_emitted" ||
            evt.event_type === "checkpoint_created" ||
            evt.event_type === "context_compacted"
          ) {
            void loadSessionDetail(workspaceId, selectedSessionId, true);
          }

          if (evt.event_type === "approval_requested") {
            announce("Human approval required before consequential tool execution.");
          } else if (evt.event_type === "turn_completed") {
            announce("AI turn completed.");
          } else if (evt.event_type === "context_compacted") {
            announce("Session context compacted into a durable checkpoint.");
          }
        },
      });

      streamClientRef.current = client;
      client.connect();
    };

    void start();

    return () => {
      cancelled = true;
      if (streamClientRef.current) {
        streamClientRef.current.disconnect();
        streamClientRef.current = null;
      }
    };
  }, [workspaceId, selectedSessionId, loadSessionDetail, announce]);

  // --- Handlers ---

  async function handleCreateSession(e: React.FormEvent) {
    e.preventDefault();
    if (!workspaceId) return;
    setCreatingSession(true);
    setError(null);
    try {
      const created = await aiRuntimeClient.createSession(workspaceId, {
        title: newTitle.trim() || undefined,
        persona_id: newPersona,
        client_id: newClientId || undefined,
      });
      setSessions((prev) => [created, ...prev.filter((s) => s.id !== created.id)]);
      setNewTitle("");
      setShowNewSessionForm(false);
      selectSession(created.id);
      announce(`Created durable session ${created.title || created.id.slice(0, 8)}.`);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Failed to create durable session.");
    } finally {
      setCreatingSession(false);
    }
  }

  async function submitTurnMessage(
    messageText: string,
    overrideTaskType?: "" | WorkerTaskType
  ) {
    if (!workspaceId || !selectedSessionId || !messageText.trim()) return;
    setSubmittingTurn(true);
    setError(null);

    let parsedToolRequest:
      | { tool_name: string; arguments: Record<string, unknown> }
      | undefined;

    if (showToolAttach && toolNameInput.trim()) {
      try {
        const parsedArgs = JSON.parse(toolArgsInput || "{}") as unknown;
        if (!parsedArgs || typeof parsedArgs !== "object" || Array.isArray(parsedArgs)) {
          throw new Error("Tool arguments must be a JSON object.");
        }
        parsedToolRequest = {
          tool_name: toolNameInput.trim(),
          arguments: parsedArgs as Record<string, unknown>,
        };
      } catch (err) {
        setError(
          err instanceof Error ? err.message : "Invalid JSON in attached tool arguments."
        );
        setSubmittingTurn(false);
        return;
      }
    }

    try {
      const res = await aiRuntimeClient.createTurn(
        workspaceId,
        selectedSessionId,
        {
          message: messageText.trim(),
          task_type: (overrideTaskType ?? taskType) || undefined,
          tool_request: parsedToolRequest,
        },
        generateIdempotencyKey("turn")
      );
      setMessageInput("");
      if (parsedToolRequest) {
        setToolNameInput("");
        setToolArgsInput("{}");
        setShowToolAttach(false);
      }

      if (res.events?.length) {
        setEvents((prev) => mergeEventsById(prev, res.events));
        const maxSeq = res.events.reduce((m, e) => Math.max(m, e.sequence), 0);
        streamClientRef.current?.advanceCursor(maxSeq);
        for (const evt of res.events) {
          streamClientRef.current?.markEventSeen(evt.event_id);
        }
      }

      await loadSessionDetail(workspaceId, selectedSessionId, true);
      announce(`Submitted turn #${res.turn.turn_number}.`);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Failed to submit turn.");
    } finally {
      setSubmittingTurn(false);
    }
  }

  function handleComposerSubmit(e: React.FormEvent) {
    e.preventDefault();
    void submitTurnMessage(messageInput);
  }

  function handleComposerKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault();
      if (!submittingTurn && messageInput.trim()) {
        void submitTurnMessage(messageInput);
      }
    }
  }

  async function handleInterrupt() {
    if (!workspaceId || !selectedSessionId) return;
    setActionBusy("interrupt");
    setError(null);
    try {
      await aiRuntimeClient.interruptSession(
        workspaceId,
        selectedSessionId,
        "Interrupted from Live AI Console"
      );
      await loadSessionDetail(workspaceId, selectedSessionId, true);
      announce("Session interrupted.");
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Failed to interrupt session.");
    } finally {
      setActionBusy(null);
    }
  }

  async function handleResume(turnId?: string) {
    if (!workspaceId || !selectedSessionId) return;
    setActionBusy("resume");
    setError(null);
    try {
      await aiRuntimeClient.resumeSession(workspaceId, selectedSessionId, turnId);
      await loadSessionDetail(workspaceId, selectedSessionId, true);
      announce(turnId ? "Turn retried from checkpoint." : "Session resumed from latest checkpoint.");
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Failed to resume session.");
    } finally {
      setActionBusy(null);
    }
  }

  async function handleCompact() {
    if (!workspaceId || !selectedSessionId) return;
    setActionBusy("compact");
    setError(null);
    try {
      const result = await aiRuntimeClient.compactSession(workspaceId, selectedSessionId);
      setDetail((prev) =>
        prev
          ? {
              ...prev,
              context: result.context,
              latest_checkpoint: result.checkpoint,
            }
          : prev
      );
      await loadSessionDetail(workspaceId, selectedSessionId, true);
      announce("Context compacted into a durable checkpoint.");
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Failed to compact context.");
    } finally {
      setActionBusy(null);
    }
  }

  async function handleResolveApproval(
    approval: AiApprovalRecord,
    decision: "approved" | "rejected",
    reviewNotes: string
  ) {
    if (!workspaceId || !selectedSessionId) return;
    setActionBusy(`approval:${approval.id}`);
    setError(null);
    try {
      await aiRuntimeClient.resolveApproval(workspaceId, approval.id, {
        decision,
        review_notes: reviewNotes.trim() || undefined,
        expected_subject_sha256: approval.subject_sha256,
      });
      await loadSessionDetail(workspaceId, selectedSessionId, true);
      announce(`Approval ${decision}.`);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : `Failed to ${decision} approval.`);
    } finally {
      setActionBusy(null);
    }
  }

  async function handleCancelTool(toolCallId: string) {
    if (!workspaceId || !selectedSessionId) return;
    setActionBusy(`tool:${toolCallId}`);
    setError(null);
    try {
      await aiRuntimeClient.cancelToolCall(
        workspaceId,
        toolCallId,
        "Cancelled by operator from Live AI Console"
      );
      await loadSessionDetail(workspaceId, selectedSessionId, true);
      announce("Tool call cancelled.");
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Failed to cancel tool call.");
    } finally {
      setActionBusy(null);
    }
  }

  // --- Derived Timeline & View Models ---

  const visibleEvents = useMemo(
    () => events.filter((e) => e.visibility !== "internal"),
    [events]
  );

  // Accumulate streamed text deltas per turn (strictly user-visible, never internal CoT)
  const assistantTextByTurn = useMemo(() => {
    const map = new Map<string, string>();
    for (const msg of detail?.messages ?? []) {
      if (msg.role === "assistant" && msg.visibility !== "internal" && msg.turn_id) {
        const text =
          typeof msg.content.text === "string"
            ? msg.content.text
            : typeof msg.content.summary === "string"
              ? msg.content.summary
              : typeof msg.content.message === "string"
                ? msg.content.message
                : "";
        if (text) map.set(msg.turn_id, text);
      }
    }
    for (const evt of visibleEvents) {
      if (!evt.turn_id) continue;
      if (evt.event_type === "text_delta") {
        const delta =
          typeof evt.payload.delta === "string"
            ? evt.payload.delta
            : typeof evt.payload.text === "string"
              ? evt.payload.text
              : "";
        if (delta) {
          map.set(evt.turn_id, `${map.get(evt.turn_id) ?? ""}${delta}`);
        }
      } else if (evt.event_type === "turn_completed") {
        const finalMsg =
          typeof evt.payload.assistant_summary === "string"
            ? evt.payload.assistant_summary
            : typeof evt.payload.summary === "string"
              ? evt.payload.summary
              : typeof evt.payload.message === "string"
                ? evt.payload.message
                : "";
        if (finalMsg && !map.get(evt.turn_id)) {
          map.set(evt.turn_id, finalMsg);
        }
      }
    }
    return map;
  }, [detail?.messages, visibleEvents]);

  // Latest operational status event (distinct from assistant conversation)
  const latestOperationalEvent = useMemo(() => {
    for (let i = visibleEvents.length - 1; i >= 0; i -= 1) {
      const evt = visibleEvents[i];
      if (
        evt.event_type === "status_update" ||
        evt.event_type === "turn_started" ||
        evt.event_type === "tool_started" ||
        evt.event_type === "tool_progress" ||
        evt.event_type === "approval_requested" ||
        evt.event_type === "checkpoint_created" ||
        evt.event_type === "context_compacted" ||
        evt.event_type === "turn_interrupted" ||
        evt.event_type === "turn_failed"
      ) {
        return evt;
      }
    }
    return null;
  }, [visibleEvents]);

  const pendingApprovals = useMemo(
    () => (detail?.approvals ?? []).filter((a) => a.status === "pending"),
    [detail?.approvals]
  );

  const turns = useMemo(
    () => [...(detail?.turns ?? [])].sort((a, b) => a.turn_number - b.turn_number),
    [detail?.turns]
  );

  const latestTurn = turns[turns.length - 1] ?? null;
  const canRetryLatestTurn =
    latestTurn !== null &&
    (latestTurn.status === "failed" || latestTurn.status === "interrupted");

  const activeSession = detail?.session ?? sessions.find((s) => s.id === selectedSessionId) ?? null;
  const context: ContextReading | null = detail?.context ?? null;
  const utilizationPct = context ? Math.min(100, Math.round(context.utilization_ratio * 100)) : 0;
  const conn = connectionMeta(streamState);

  if (!activeWorkspace) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>Create a workspace first</CardTitle>
          <CardDescription>
            Durable AI sessions run strictly inside a tenant-isolated workspace.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <Link href="/onboarding/workspace">
            <Button>Create workspace</Button>
          </Link>
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-5">
      {/* Screen-reader polite status announcer */}
      <div className="sr-only" role="status" aria-live="polite" aria-atomic="true">
        {announcement}
      </div>

      {/* Top Header & Live Connection Pill */}
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <h1 className="text-2xl font-semibold tracking-tight text-foreground">
              Live Durable AI Runtime
            </h1>
            <span
              role="status"
              aria-live="polite"
              className={cn(
                "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium",
                conn.pillClass
              )}
            >
              <span
                className={cn(
                  "h-2 w-2 rounded-full",
                  conn.dotClass,
                  conn.pulse && "animate-pulse motion-reduce:animate-none"
                )}
                aria-hidden="true"
              />
              {conn.label}
              {selectedSessionId && (
                <span className="font-mono text-[11px] opacity-80">· seq #{cursorSequence}</span>
              )}
            </span>
          </div>
          <p className="mt-1 text-sm text-neutral-400">
            Durable sessions with cursor-based SSE replay, gap detection, exact-hash approval
            gates, typed artifacts, and context headroom checkpoints.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              void loadSessions();
              if (workspaceId && selectedSessionId) {
                void loadSessionDetail(workspaceId, selectedSessionId, false);
              }
            }}
            disabled={loadingSessions || loadingDetail}
          >
            <RefreshCw
              className={cn(
                "h-3.5 w-3.5",
                (loadingSessions || loadingDetail) &&
                  "animate-spin motion-reduce:animate-none"
              )}
            />
            Sync
          </Button>
          <Button
            type="button"
            size="sm"
            className="bg-white text-black hover:bg-neutral-200"
            onClick={() => setShowNewSessionForm((prev) => !prev)}
          >
            <Plus className="h-3.5 w-3.5" />
            New Durable Session
          </Button>
        </div>
      </header>

      {error && <Alert variant="destructive">{error}</Alert>}

      {/* Collapsible New Durable Session Panel */}
      {showNewSessionForm && (
        <Card className="border-primary/30">
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-base">
              <Sparkles className="h-4 w-4 text-neutral-900" />
              Start New Durable Session
            </CardTitle>
            <CardDescription>
              Creates an append-only event stream and resumable checkpoint ledger scoped to{" "}
              {activeWorkspace.workspace_name}.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form
              onSubmit={handleCreateSession}
              className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4"
            >
              <div className="space-y-1.5">
                <Label htmlFor="newSessionTitle">Session Title (optional)</Label>
                <Input
                  id="newSessionTitle"
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  placeholder="e.g. Q2 Paid Launch Plan"
                  maxLength={240}
                />
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="newSessionPersona">Agent Persona</Label>
                <select
                  id="newSessionPersona"
                  value={newPersona}
                  onChange={(e) => setNewPersona(e.target.value)}
                  className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  {PERSONA_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="newSessionClient">Client Scope (optional)</Label>
                <select
                  id="newSessionClient"
                  value={newClientId}
                  onChange={(e) => setNewClientId(e.target.value)}
                  className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <option value="">Workspace-wide</option>
                  {clients.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </div>

              <div className="flex items-end gap-2">
                <Button type="submit" disabled={creatingSession} className="flex-1">
                  {creatingSession ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin motion-reduce:animate-none" />
                      Creating...
                    </>
                  ) : (
                    <>
                      <Bot className="h-4 w-4" />
                      Launch Session
                    </>
                  )}
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  onClick={() => setShowNewSessionForm(false)}
                >
                  Cancel
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      )}

      {/* Main 3-Column Console Layout */}
      <div className="grid gap-5 xl:grid-cols-[260px_minmax(0,1fr)_300px]">
        {/* Left Rail: Durable Sessions */}
        <aside aria-label="Durable sessions list" className="space-y-3">
          <Card>
            <CardHeader className="p-4 pb-3">
              <CardTitle className="text-sm font-semibold">
                Sessions ({sessions.length})
              </CardTitle>
              <CardDescription className="text-xs">
                Select a session to replay events and attach live SSE.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-2 p-3 pt-0">
              {loadingSessions && sessions.length === 0 ? (
                <div className="flex items-center gap-2 py-4 text-xs text-muted-foreground">
                  <Loader2 className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none" />
                  Loading sessions...
                </div>
              ) : sessions.length === 0 ? (
                <div className="space-y-2 rounded-lg border border-dashed border-border p-3 text-xs text-muted-foreground">
                  <p>No durable sessions yet in this workspace.</p>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    className="w-full"
                    onClick={() => setShowNewSessionForm(true)}
                  >
                    <Plus className="h-3.5 w-3.5" />
                    Create first session
                  </Button>
                </div>
              ) : (
                <ul className="max-h-[560px] space-y-1.5 overflow-y-auto pr-0.5">
                  {sessions.map((session) => {
                    const isSelected = session.id === selectedSessionId;
                    return (
                      <li key={session.id}>
                        <button
                          type="button"
                          aria-current={isSelected ? "true" : undefined}
                          onClick={() => selectSession(session.id)}
                          className={cn(
                            "w-full rounded-lg border p-2.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring motion-reduce:transition-none",
                            isSelected
                              ? "border-neutral-900 bg-neutral-100 shadow-2xs"
                              : "border-border bg-card hover:bg-muted/40"
                          )}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <p className="truncate text-xs font-semibold text-neutral-900">
                              {session.title || `Session ${session.id.slice(0, 8)}`}
                            </p>
                            <span
                              className={cn(
                                "shrink-0 rounded-full border px-1.5 py-0.5 text-[10px] font-medium capitalize",
                                statusPillClass(session.status)
                              )}
                            >
                              {session.status.replace(/_/g, " ")}
                            </span>
                          </div>
                          <div className="mt-1.5 flex items-center justify-between text-[11px] text-muted-foreground">
                            <span className="truncate font-mono">{session.persona_id}</span>
                            <span className="font-mono">seq #{session.last_sequence}</span>
                          </div>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </CardContent>
          </Card>
        </aside>

        {/* Center Pane: Operational Status, Timeline & Turn Composer */}
        <section aria-label="Live session timeline and composer" className="min-w-0 space-y-4">
          {!activeSession ? (
            <Card>
              <CardHeader>
                <CardTitle className="text-base">No Session Selected</CardTitle>
                <CardDescription>
                  Create a new durable session or select an existing session from the left rail to
                  stream live events, inspect tool calls, and resolve approval gates.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <Button type="button" onClick={() => setShowNewSessionForm(true)}>
                  <Plus className="h-4 w-4" />
                  New Durable Session
                </Button>
              </CardContent>
            </Card>
          ) : (
            <>
              {/* Session Control Bar */}
              <Card>
                <CardContent className="flex flex-wrap items-center justify-between gap-3 p-4">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="truncate text-base font-semibold text-foreground">
                        {activeSession.title || `Session ${activeSession.id.slice(0, 8)}`}
                      </h2>
                      <Badge
                        variant="outline"
                        className={cn("capitalize", statusPillClass(activeSession.status))}
                      >
                        {activeSession.status.replace(/_/g, " ")}
                      </Badge>
                    </div>
                    <p className="mt-0.5 font-mono text-[11px] text-muted-foreground">
                      {activeSession.id} · {activeSession.persona_id} ({activeSession.persona_version})
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5">
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={
                        actionBusy !== null ||
                        activeSession.status === "completed" ||
                        activeSession.status === "cancelled"
                      }
                      onClick={() => void handleInterrupt()}
                    >
                      {actionBusy === "interrupt" ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none" />
                      ) : (
                        <PauseCircle className="h-3.5 w-3.5" />
                      )}
                      Interrupt
                    </Button>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={
                        actionBusy !== null ||
                        (activeSession.status !== "interrupted" &&
                          activeSession.status !== "waiting_approval")
                      }
                      onClick={() => void handleResume()}
                    >
                      {actionBusy === "resume" ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none" />
                      ) : (
                        <Play className="h-3.5 w-3.5" />
                      )}
                      Resume
                    </Button>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      disabled={actionBusy !== null}
                      onClick={() => void handleCompact()}
                    >
                      {actionBusy === "compact" ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none" />
                      ) : (
                        <Layers className="h-3.5 w-3.5" />
                      )}
                      Compact
                    </Button>
                    {canRetryLatestTurn && latestTurn && (
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        disabled={actionBusy !== null || submittingTurn}
                        onClick={() => void handleResume(latestTurn.id)}
                      >
                        <RotateCcw className="h-3.5 w-3.5" />
                        Retry Turn
                      </Button>
                    )}
                  </div>
                </CardContent>
              </Card>

              {/* Operational Status Banner (strictly distinct from assistant messages; no hidden CoT) */}
              {latestOperationalEvent && (
                <div
                  role="status"
                  aria-live="polite"
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-indigo-500/25 bg-indigo-500/6 px-3.5 py-2.5 text-xs"
                >
                  <div className="flex items-center gap-2 text-foreground">
                    <Activity className="h-3.5 w-3.5 shrink-0 text-indigo-600" aria-hidden="true" />
                    <span className="font-mono font-semibold text-indigo-800">
                      {latestOperationalEvent.event_type}
                    </span>
                    <span className="text-muted-foreground">
                      {typeof latestOperationalEvent.payload.message === "string"
                        ? latestOperationalEvent.payload.message
                        : typeof latestOperationalEvent.payload.phase === "string"
                          ? `Phase: ${latestOperationalEvent.payload.phase}`
                          : `Source: ${latestOperationalEvent.source}`}
                    </span>
                  </div>
                  <span className="font-mono text-[11px] text-muted-foreground">
                    seq #{latestOperationalEvent.sequence} ·{" "}
                    {formatTimestamp(latestOperationalEvent.created_at)}
                  </span>
                </div>
              )}

              {/* Highlighted Pending Approvals Queue */}
              {pendingApprovals.length > 0 && (
                <section aria-label="Pending human approvals" className="space-y-3">
                  <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-amber-900">
                    <ShieldAlert className="h-4 w-4 text-amber-600" aria-hidden="true" />
                    Pending Human Approval ({pendingApprovals.length})
                  </div>
                  {pendingApprovals.map((approval) => (
                    <ApprovalCard
                      key={approval.id}
                      approval={approval}
                      nowMs={nowMs}
                      busy={actionBusy === `approval:${approval.id}`}
                      onResolve={(app, decision, notes) =>
                        void handleResolveApproval(app, decision, notes)
                      }
                    />
                  ))}
                </section>
              )}

              {/* Live Turn & Stream Timeline */}
              <Card>
                <CardHeader className="p-4 pb-3">
                  <div className="flex items-center justify-between gap-2">
                    <div>
                      <CardTitle className="text-sm font-semibold">
                        Durable Execution Timeline ({turns.length} turn
                        {turns.length === 1 ? "" : "s"})
                      </CardTitle>
                      <CardDescription className="text-xs">
                        User messages, streamed assistant outputs, allowlisted tool calls,
                        approvals, and schema-validated artifacts.
                      </CardDescription>
                    </div>
                    {loadingDetail && (
                      <Loader2
                        className="h-4 w-4 animate-spin text-muted-foreground motion-reduce:animate-none"
                        aria-label="Refreshing timeline"
                      />
                    )}
                  </div>
                </CardHeader>
                <CardContent className="space-y-4 p-4 pt-0">
                  <div
                    role="log"
                    aria-live="polite"
                    aria-relevant="additions text"
                    aria-label="Conversation and execution stream"
                    className="space-y-4"
                  >
                    {turns.length === 0 ? (
                      <div className="rounded-lg border border-dashed border-border bg-muted/20 p-6 text-center text-sm text-muted-foreground">
                        Send a prompt below to start Turn #1 on this durable session.
                      </div>
                    ) : (
                      turns.map((turn) => {
                        const turnTools = (detail?.tool_calls ?? []).filter(
                          (tc) => tc.turn_id === turn.id
                        );
                        const turnApprovals = (detail?.approvals ?? []).filter(
                          (ap) => ap.turn_id === turn.id && ap.status !== "pending"
                        );
                        const turnArtifacts = (detail?.artifacts ?? []).filter(
                          (ar) => ar.turn_id === turn.id
                        );
                        const assistantText = assistantTextByTurn.get(turn.id) ?? "";

                        return (
                          <article
                            key={turn.id}
                            aria-label={`Turn ${turn.turn_number}`}
                            className="space-y-3 rounded-xl border border-border bg-background/60 p-4"
                          >
                            {/* Turn Header + User Prompt */}
                            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-2.5">
                              <div className="flex items-center gap-2 text-xs">
                                <span className="rounded bg-neutral-900/10 px-2 py-0.5 font-mono font-semibold text-neutral-900">
                                  Turn #{turn.turn_number}
                                </span>
                                {turn.provider && (
                                  <span className="font-mono text-muted-foreground">
                                    {turn.provider}
                                    {turn.model ? ` / ${turn.model}` : ""}
                                  </span>
                                )}
                                {turn.workflow_run_id && (
                                  <span
                                    className="hidden font-mono text-[11px] text-muted-foreground sm:inline"
                                    title={turn.workflow_run_id}
                                  >
                                    run:{shortHash(turn.workflow_run_id, 8, 4)}
                                  </span>
                                )}
                              </div>
                              <div className="flex items-center gap-2">
                                <span className="text-[11px] text-muted-foreground">
                                  {formatTimestamp(turn.created_at)}
                                </span>
                                <Badge
                                  variant="outline"
                                  className={cn("capitalize", statusPillClass(turn.status))}
                                >
                                  {turn.status.replace(/_/g, " ")}
                                </Badge>
                              </div>
                            </div>

                            {/* User Prompt */}
                            <div className="rounded-lg border border-neutral-900/20 bg-neutral-900/5 px-3.5 py-2.5">
                              <p className="text-[11px] font-semibold uppercase tracking-wider text-neutral-900">
                                User Request
                              </p>
                              <p className="mt-1 whitespace-pre-wrap text-sm text-foreground">
                                {extractUserPrompt(turn)}
                              </p>
                            </div>

                            {/* Streamed / Completed Assistant Output */}
                            {assistantText && (
                              <div className="rounded-lg border border-border bg-card px-3.5 py-3">
                                <p className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                                  Assistant Response
                                </p>
                                <p className="mt-1 whitespace-pre-wrap text-sm leading-relaxed text-foreground">
                                  {assistantText}
                                </p>
                              </div>
                            )}

                            {turn.error_summary && (
                              <Alert variant="destructive" className="text-xs">
                                <span className="font-mono font-semibold">
                                  {turn.error_code || "TURN_ERROR"}:
                                </span>{" "}
                                {turn.error_summary}
                              </Alert>
                            )}

                            {/* Tool Call Cards */}
                            {turnTools.length > 0 && (
                              <div className="space-y-2">
                                {turnTools.map((tc) => (
                                  <ToolCallCard
                                    key={tc.id}
                                    toolCall={tc}
                                    cancelling={actionBusy === `tool:${tc.id}`}
                                    onCancel={(id) => void handleCancelTool(id)}
                                  />
                                ))}
                              </div>
                            )}

                            {/* Resolved Historical Approvals for this Turn */}
                            {turnApprovals.length > 0 && (
                              <div className="space-y-2">
                                {turnApprovals.map((ap) => (
                                  <ApprovalCard
                                    key={ap.id}
                                    approval={ap}
                                    nowMs={nowMs}
                                    busy={false}
                                    onResolve={() => undefined}
                                  />
                                ))}
                              </div>
                            )}

                            {/* Typed Artifact Cards */}
                            {turnArtifacts.length > 0 && (
                              <div className="space-y-2">
                                {turnArtifacts.map((artifact) => (
                                  <ArtifactCard key={artifact.id} artifact={artifact} />
                                ))}
                              </div>
                            )}
                          </article>
                        );
                      })
                    )}
                  </div>

                  {/* Collapsible Operational SSE Event Log (User/Operator visible only) */}
                  <details className="rounded-lg border border-border bg-muted/20">
                    <summary className="cursor-pointer px-3 py-2 text-xs font-medium text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                      Operational Event Ledger ({visibleEvents.length} events · cursor #
                      {cursorSequence})
                    </summary>
                    <div className="max-h-52 overflow-y-auto border-t border-border p-2.5">
                      {visibleEvents.length === 0 ? (
                        <p className="text-xs text-muted-foreground">No events replayed yet.</p>
                      ) : (
                        <ul className="space-y-1 font-mono text-[11px]">
                          {visibleEvents.slice(-40).map((evt) => (
                            <li
                              key={evt.event_id || evt.id}
                              className="flex items-center justify-between gap-2 rounded px-1.5 py-0.5 hover:bg-card"
                            >
                              <span className="truncate text-foreground">
                                <span className="text-neutral-900">#{evt.sequence}</span>{" "}
                                {evt.event_type}{" "}
                                <span className="text-muted-foreground">({evt.source})</span>
                              </span>
                              <span className="shrink-0 text-muted-foreground">
                                {formatTimestamp(evt.created_at)}
                              </span>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </details>
                </CardContent>
              </Card>

              {/* Turn Composer */}
              <Card>
                <CardContent className="p-4">
                  <form onSubmit={handleComposerSubmit} className="space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <Label htmlFor="turnTaskType" className="shrink-0">
                          Routing Mode
                        </Label>
                        <select
                          id="turnTaskType"
                          value={taskType}
                          onChange={(e) => setTaskType(e.target.value as "" | WorkerTaskType)}
                          className="h-8 rounded-md border border-border bg-background px-2.5 text-xs text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                        >
                          {TASK_TYPE_OPTIONS.map((opt) => (
                            <option key={opt.value || "auto"} value={opt.value}>
                              {opt.label}
                            </option>
                          ))}
                        </select>
                      </div>

                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        className="h-7 px-2 text-xs"
                        onClick={() => setShowToolAttach((prev) => !prev)}
                      >
                        <Wrench className="h-3 w-3" />
                        {showToolAttach ? "Hide Tool Request" : "Attach Tool Request"}
                      </Button>
                    </div>

                    {showToolAttach && (
                      <div className="grid gap-3 rounded-lg border border-border bg-muted/25 p-3 sm:grid-cols-2">
                        <div className="space-y-1">
                          <Label htmlFor="toolNameInput">Allowlisted Tool Name</Label>
                          <Input
                            id="toolNameInput"
                            value={toolNameInput}
                            onChange={(e) => setToolNameInput(e.target.value)}
                            placeholder="e.g. publish.execute_post"
                          />
                        </div>
                        <div className="space-y-1">
                          <Label htmlFor="toolArgsInput">Tool Arguments (JSON)</Label>
                          <Input
                            id="toolArgsInput"
                            value={toolArgsInput}
                            onChange={(e) => setToolArgsInput(e.target.value)}
                            placeholder='{"content_item_id": "...", "channel": "instagram"}'
                            className="font-mono text-xs"
                          />
                        </div>
                      </div>
                    )}

                    <div className="space-y-1.5">
                      <Label htmlFor="turnMessageInput">Durable Turn Prompt</Label>
                      <textarea
                        id="turnMessageInput"
                        rows={3}
                        required
                        value={messageInput}
                        onChange={(e) => setMessageInput(e.target.value)}
                        onKeyDown={handleComposerKeyDown}
                        placeholder="Ask Musel to research, draft copy, emit structured artifacts, or invoke an allowlisted tool... (Cmd/Ctrl + Enter to send)"
                        className="w-full resize-y rounded-md border border-border bg-background px-3 py-2 text-sm text-foreground shadow-2xs placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                      />
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="text-[11px] text-muted-foreground">
                        Shortcut: <kbd className="rounded border border-border bg-muted px-1.5 py-0.5 font-mono text-[10px]">Cmd/Ctrl + Enter</kbd> · Auto-generates{" "}
                        <span className="font-mono">Idempotency-Key</span>
                      </p>
                      <Button
                        type="submit"
                        disabled={submittingTurn || !messageInput.trim()}
                      >
                        {submittingTurn ? (
                          <>
                            <Loader2 className="h-4 w-4 animate-spin motion-reduce:animate-none" />
                            Running Turn...
                          </>
                        ) : (
                          <>
                            <Send className="h-4 w-4" />
                            Send Durable Turn
                          </>
                        )}
                      </Button>
                    </div>
                  </form>
                </CardContent>
              </Card>
            </>
          )}
        </section>

        {/* Right Rail: Context Headroom, Usage & Checkpoints */}
        <aside aria-label="Context headroom and checkpoints" className="space-y-4">
          {/* Context Headroom & Compaction Card */}
          <Card>
            <CardHeader className="p-4 pb-3">
              <CardTitle className="flex items-center gap-2 text-sm font-semibold">
                <Cpu className="h-4 w-4 text-neutral-900" aria-hidden="true" />
                Context & Headroom
              </CardTitle>
              <CardDescription className="text-xs">
                Rolling context utilization and deterministic compaction status.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3.5 p-4 pt-0">
              {!context ? (
                <p className="text-xs text-muted-foreground">
                  Select an active session to inspect context window utilization.
                </p>
              ) : (
                <>
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-medium text-foreground">Utilization</span>
                      <span className="font-mono font-semibold text-foreground">
                        {utilizationPct}%
                      </span>
                    </div>
                    <div
                      role="progressbar"
                      aria-label="Context window utilization"
                      aria-valuemin={0}
                      aria-valuemax={100}
                      aria-valuenow={utilizationPct}
                      className="h-2.5 w-full overflow-hidden rounded-full bg-muted"
                    >
                      <div
                        className={cn(
                          "h-full rounded-full transition-all duration-300 motion-reduce:transition-none",
                          utilizationPct >= 85
                            ? "bg-red-500"
                            : utilizationPct >= 70
                              ? "bg-amber-500"
                              : "bg-neutral-500"
                        )}
                        style={{ width: `${utilizationPct}%` }}
                      />
                    </div>
                    <p className="text-[11px] text-muted-foreground">
                      <span className="font-mono font-medium text-foreground">
                        {context.headroom_units.toLocaleString()}
                      </span>{" "}
                      headroom / {context.max_context_units.toLocaleString()} max units
                    </p>
                  </div>

                  {(context.compaction_recommended || utilizationPct >= 75) && (
                    <div
                      role="alert"
                      className="space-y-2 rounded-lg border border-amber-500/40 bg-amber-500/12 p-3 text-xs text-amber-950"
                    >
                      <div className="flex items-center gap-1.5 font-semibold">
                        <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-700" />
                        Compaction Recommended
                      </div>
                      <p className="text-[11px] leading-relaxed">
                        Context headroom is nearing threshold. Compact into a durable summary
                        checkpoint without losing artifacts.
                      </p>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        disabled={actionBusy !== null}
                        onClick={() => void handleCompact()}
                        className="w-full border-amber-500/40 bg-card text-amber-950 hover:bg-amber-500/15"
                      >
                        {actionBusy === "compact" ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none" />
                        ) : (
                          <Layers className="h-3.5 w-3.5" />
                        )}
                        Compact Context Now
                      </Button>
                    </div>
                  )}

                  <dl className="grid grid-cols-2 gap-2 rounded-lg border border-border bg-muted/25 p-2.5 text-xs">
                    <div>
                      <dt className="text-[10px] uppercase tracking-wider text-muted-foreground">
                        Input Units
                      </dt>
                      <dd className="mt-0.5 font-mono font-semibold text-foreground">
                        {context.total_input_units.toLocaleString()}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[10px] uppercase tracking-wider text-muted-foreground">
                        Output Units
                      </dt>
                      <dd className="mt-0.5 font-mono font-semibold text-foreground">
                        {context.total_output_units.toLocaleString()}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[10px] uppercase tracking-wider text-muted-foreground">
                        Tool Units
                      </dt>
                      <dd className="mt-0.5 font-mono font-semibold text-foreground">
                        {context.total_tool_units.toLocaleString()}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-[10px] uppercase tracking-wider text-muted-foreground">
                        Window Msgs
                      </dt>
                      <dd className="mt-0.5 font-mono font-semibold text-foreground">
                        {context.window_message_count} / {context.message_count}
                      </dd>
                    </div>
                  </dl>

                  {context.memory_scopes.length > 0 && (
                    <div className="space-y-1">
                      <p className="text-[10px] font-medium uppercase tracking-wider text-muted-foreground">
                        Active Memory Scopes
                      </p>
                      <div className="flex flex-wrap gap-1">
                        {context.memory_scopes.map((scope) => (
                          <span
                            key={scope}
                            className="rounded border border-border bg-card px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground"
                          >
                            {scope}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </>
              )}
            </CardContent>
          </Card>

          {/* Checkpoints & Stream Cursor Health Card */}
          <Card>
            <CardHeader className="p-4 pb-3">
              <CardTitle className="flex items-center gap-2 text-sm font-semibold">
                <GitCommitHorizontal className="h-4 w-4 text-neutral-900" aria-hidden="true" />
                Checkpoints & Replay
              </CardTitle>
              <CardDescription className="text-xs">
                Deterministic recovery points and SSE cursor state.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3 p-4 pt-0">
              {detail?.latest_checkpoint ? (
                <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/8 p-3 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1 font-semibold text-emerald-900">
                      <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
                      Latest Checkpoint
                    </span>
                    <Badge variant="outline" className="font-mono text-[10px]">
                      seq #{detail.latest_checkpoint.sequence}
                    </Badge>
                  </div>
                  <p className="mt-1 font-mono text-[11px] text-emerald-900/90">
                    {detail.latest_checkpoint.checkpoint_type} · v
                    {detail.latest_checkpoint.schema_version}
                  </p>
                  <p
                    className="mt-0.5 font-mono text-[10px] text-muted-foreground"
                    title={detail.latest_checkpoint.state_sha256}
                  >
                    sha256: {shortHash(detail.latest_checkpoint.state_sha256, 12, 6)}
                  </p>
                </div>
              ) : (
                <p className="text-xs text-muted-foreground">No checkpoints recorded yet.</p>
              )}

              {checkpoints.length > 1 && (
                <ul className="max-h-40 space-y-1.5 overflow-y-auto text-xs">
                  {checkpoints.slice(0, 8).map((cp) => (
                    <li
                      key={cp.id}
                      className="flex items-center justify-between rounded border border-border bg-muted/20 px-2.5 py-1.5"
                    >
                      <span className="truncate font-mono text-[11px] text-foreground">
                        {cp.checkpoint_type}
                      </span>
                      <span className="shrink-0 font-mono text-[10px] text-muted-foreground">
                        #{cp.sequence}
                      </span>
                    </li>
                  ))}
                </ul>
              )}

              <div className="space-y-1 border-t border-border pt-2.5 font-mono text-[11px] text-muted-foreground">
                <div className="flex items-center justify-between">
                  <span>SSE Cursor</span>
                  <span className="text-foreground">#{cursorSequence}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span>Gap Reloads</span>
                  <span className="text-foreground">{gapReloadCount}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span>Artifacts Emitted</span>
                  <span className="text-foreground">{detail?.artifacts.length ?? 0}</span>
                </div>
              </div>
            </CardContent>
          </Card>
        </aside>
      </div>
    </div>
  );
}

export default function AiRuntimePage() {
  return (
    <Suspense
      fallback={
        <div className="flex items-center gap-2 py-12 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin motion-reduce:animate-none" />
          Loading Live Durable AI Runtime...
        </div>
      }
    >
      <AiRuntimeConsole />
    </Suspense>
  );
}
