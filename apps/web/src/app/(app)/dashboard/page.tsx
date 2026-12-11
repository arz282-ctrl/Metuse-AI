"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowRight,
  Bot,
  Building2,
  CalendarClock,
  Clock,
  Film,
  Link2,
  Loader2,
  Megaphone,
  Plus,
  ShieldCheck,
  Users,
} from "lucide-react";
import { useAuth } from "@/lib/auth-context";
import { apiClient, ApiClientError } from "@/lib/api-client";
import type { AuditLogRecord, ClientRecord } from "@/lib/types";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Alert, Badge } from "@/components/ui/badge";
import { MetuseMark } from "@/components/ui/metuse-logo";

const QUICK_MODULES = [
  {
    href: "/ai",
    title: "AI Runtime",
    desc: "Durable sessions, checkpoints, and SSE event replay",
    icon: Bot,
  },
  {
    href: "/video",
    title: "Video Studio",
    desc: "Scene generation & Ucuts cloud editing",
    icon: Film,
  },
  {
    href: "/publishing",
    title: "Publishing",
    desc: "Version-bound approvals & Reels scheduling",
    icon: CalendarClock,
  },
  {
    href: "/ads",
    title: "Ads Ops",
    desc: "Meta campaigns, CAPI, and spend controls",
    icon: Megaphone,
  },
] as const;

export default function DashboardPage() {
  const { user, workspaces, activeWorkspace } = useAuth();
  const [clients, setClients] = useState<ClientRecord[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogRecord[]>([]);
  const [loadingData, setLoadingData] = useState(false);
  const [dataError, setDataError] = useState<string | null>(null);

  useEffect(() => {
    if (!activeWorkspace) {
      setClients([]);
      setAuditLogs([]);
      return;
    }
    let cancelled = false;
    async function load() {
      setLoadingData(true);
      setDataError(null);
      try {
        const [clientList, auditRes] = await Promise.all([
          apiClient.listClients(activeWorkspace!.workspace_id),
          apiClient.listAuditLogs(activeWorkspace!.workspace_id, 8),
        ]);
        if (!cancelled) {
          setClients(clientList);
          setAuditLogs(auditRes.items);
        }
      } catch (err) {
        if (!cancelled) {
          setDataError(
            err instanceof ApiClientError ? err.message : "Failed to load workspace overview."
          );
        }
      } finally {
        if (!cancelled) setLoadingData(false);
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [activeWorkspace]);

  if (!activeWorkspace) {
    return (
      <div className="mx-auto max-w-xl py-8">
        <Card>
          <CardHeader>
            <CardTitle className="text-lg">
              Welcome, {user?.full_name || user?.email || "Operator"}
            </CardTitle>
            <CardDescription>
              Create your first Agency or Creator workspace to unlock client onboarding and
              tenant-isolated AI operations.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <Link href="/onboarding/workspace">
              <Button variant="pill">
                <Building2 className="h-4 w-4" />
                Create first workspace
              </Button>
            </Link>
          </CardContent>
        </Card>
      </div>
    );
  }

  const displayName = user?.full_name || user?.email?.split("@")[0] || "Operator";

  return (
    <div className="space-y-6">
      {/* Minimal Welcome Hero Banner (aligned with Brand Board 1 Dashboard Preview) */}
      <div className="relative overflow-hidden rounded-xl border border-[#2E3030] bg-[#1A1B1B] p-6 sm:p-7">
        <div
          aria-hidden
          className="pointer-events-none absolute -bottom-10 -right-8 opacity-[0.045] select-none"
        >
          <MetuseMark className="h-48 w-72 text-[#F5F5F5]" />
        </div>

        <div className="relative flex flex-col justify-between gap-5 sm:flex-row sm:items-end">
          <div>
            <p className="text-xs font-medium text-[#9A9D9D]">
              {activeWorkspace.workspace_name} ·{" "}
              <span className="capitalize">
                {activeWorkspace.role_name.replace(/_/g, " ")}
              </span>
            </p>
            <h1 className="mt-1.5 text-2xl font-semibold tracking-[-0.04em] text-[#F5F5F5] sm:text-3xl">
              Welcome back, {displayName}
            </h1>
            <p className="mt-1 text-sm text-[#9A9D9D]">
              Your workspace is isolated and ready to orchestrate durable AI runs.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Link href="/ai">
              <Button variant="pill" size="sm">
                Launch AI Runtime
                <ArrowRight className="h-3.5 w-3.5" />
              </Button>
            </Link>
            <Link href="/onboarding/client">
              <Button variant="secondary" size="sm">
                <Plus className="h-3.5 w-3.5" />
                Client
              </Button>
            </Link>
          </div>
        </div>
      </div>

      {dataError && <Alert variant="destructive">{dataError}</Alert>}

      {/* Minimal KPI Strip (aligned with Brand Board 2 Dashboard Preview) */}
      <div className="grid gap-4 sm:grid-cols-3">
        <Card>
          <CardHeader className="pb-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-[#9A9D9D]">Clients</span>
              <Users className="h-4 w-4 text-[#9A9D9D]" />
            </div>
            <div className="mt-1 flex items-baseline gap-2.5">
              <span className="tabular-nums text-2xl font-semibold tracking-[-0.03em] text-[#F5F5F5]">
                {loadingData ? "—" : clients.length}
              </span>
              <Badge variant="secondary">Scoped</Badge>
            </div>
          </CardHeader>
          <CardContent className="text-xs text-[#6C7070]">
            Isolated to {activeWorkspace.workspace_name}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-[#9A9D9D]">Workspaces</span>
              <Building2 className="h-4 w-4 text-[#9A9D9D]" />
            </div>
            <div className="mt-1 flex items-baseline gap-2.5">
              <span className="tabular-nums text-2xl font-semibold tracking-[-0.03em] text-[#F5F5F5]">
                {workspaces.length}
              </span>
              <Badge variant="secondary">{activeWorkspace.workspace_type}</Badge>
            </div>
          </CardHeader>
          <CardContent className="text-xs text-[#6C7070]">
            Active memberships under PostgreSQL RLS
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-[#9A9D9D]">Isolation & Audit</span>
              <ShieldCheck className="h-4 w-4 text-[#F5F5F5]" />
            </div>
            <div className="mt-1 flex items-baseline gap-2.5">
              <span className="text-2xl font-semibold tracking-[-0.03em] text-[#F5F5F5]">
                FORCE RLS
              </span>
              <Badge variant="outline">Active</Badge>
            </div>
          </CardHeader>
          <CardContent className="text-xs text-[#6C7070]">
            Append-only audit · {user?.auth_source ?? "session"}
          </CardContent>
        </Card>
      </div>

      {/* Quick Module Grid */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {QUICK_MODULES.map((mod) => {
          const Icon = mod.icon;
          return (
            <Link
              key={mod.href}
              href={mod.href}
              className="group flex flex-col justify-between rounded-xl border border-[#2E3030] bg-[#1A1B1B] p-4 transition-colors duration-150 hover:border-[#464949] hover:bg-[#202222]"
            >
              <div className="flex items-center justify-between">
                <span className="flex h-8 w-8 items-center justify-center rounded-lg border border-[#2E3030] bg-[#242525] text-[#F5F5F5]">
                  <Icon className="h-4 w-4" />
                </span>
                <ArrowRight className="h-3.5 w-3.5 text-[#6C7070] transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-[#F5F5F5]" />
              </div>
              <div className="mt-4">
                <p className="text-sm font-medium text-[#F5F5F5]">{mod.title}</p>
                <p className="mt-0.5 text-xs leading-relaxed text-[#9A9D9D]">{mod.desc}</p>
              </div>
            </Link>
          );
        })}
      </div>

      {/* Clients & Audit Activity */}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0">
            <div>
              <CardTitle>Clients</CardTitle>
              <CardDescription className="mt-0.5">
                Accounts managed in this workspace
              </CardDescription>
            </div>
            <Link
              href="/clients"
              className="text-xs font-medium text-[#9A9D9D] transition-colors hover:text-[#F5F5F5]"
            >
              View all
            </Link>
          </CardHeader>
          <CardContent>
            {loadingData ? (
              <div className="flex items-center gap-2 py-6 text-xs text-[#9A9D9D]">
                <Loader2 className="h-4 w-4 animate-spin text-[#F5F5F5]" /> Loading clients...
              </div>
            ) : clients.length === 0 ? (
              <div className="rounded-xl border border-dashed border-[#2E3030] bg-[#141515] p-6 text-center">
                <p className="text-xs text-[#9A9D9D]">No clients onboarded yet.</p>
                <div className="mt-3 flex justify-center gap-2">
                  <Link href="/onboarding/client">
                    <Button size="sm" variant="secondary">
                      Add first client
                    </Button>
                  </Link>
                  <Link href="/connections">
                    <Button size="sm" variant="ghost">
                      <Link2 className="h-3.5 w-3.5" />
                      Connect Meta
                    </Button>
                  </Link>
                </div>
              </div>
            ) : (
              <ul className="divide-y divide-[#2E3030]">
                {clients.slice(0, 5).map((client) => (
                  <li
                    key={client.id}
                    className="flex items-center justify-between py-2.5 text-sm first:pt-0 last:pb-0"
                  >
                    <div>
                      <p className="font-medium text-[#F5F5F5]">{client.name}</p>
                      <p className="font-mono text-[11px] text-[#9A9D9D]">{client.slug}</p>
                    </div>
                    <Badge variant={client.status === "active" ? "secondary" : "outline"}>
                      {client.status}
                    </Badge>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Audit stream</CardTitle>
            <CardDescription>Append-only workspace activity ledger</CardDescription>
          </CardHeader>
          <CardContent>
            {loadingData ? (
              <div className="flex items-center gap-2 py-6 text-xs text-[#9A9D9D]">
                <Loader2 className="h-4 w-4 animate-spin text-[#F5F5F5]" /> Loading audit trail...
              </div>
            ) : auditLogs.length === 0 ? (
              <div className="rounded-xl border border-dashed border-[#2E3030] bg-[#141515] p-6 text-center">
                <p className="text-xs text-[#9A9D9D]">No workspace audit events recorded yet.</p>
              </div>
            ) : (
              <ul className="divide-y divide-[#2E3030]">
                {auditLogs.map((log) => (
                  <li
                    key={log.id}
                    className="flex items-center justify-between gap-3 py-2.5 text-xs first:pt-0 last:pb-0"
                  >
                    <div className="min-w-0 space-y-0.5">
                      <p className="truncate font-mono font-medium text-[#F5F5F5]">{log.action}</p>
                      <p className="truncate text-[11px] text-[#9A9D9D]">
                        target · {log.target_type}
                      </p>
                    </div>
                    <span className="tabular-nums flex shrink-0 items-center gap-1 text-[11px] text-[#6C7070]">
                      <Clock className="h-3 w-3" />
                      {new Date(log.created_at).toLocaleTimeString()}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
