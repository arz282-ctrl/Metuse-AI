"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { Loader2, Plus, Users } from "lucide-react";
import { useAuth } from "@/lib/auth-context";
import { apiClient, ApiClientError } from "@/lib/api-client";
import type { ClientRecord } from "@/lib/types";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Alert, Badge } from "@/components/ui/badge";

export default function ClientsPage() {
  const { activeWorkspace } = useAuth();
  const [clients, setClients] = useState<ClientRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!activeWorkspace) return;
    let cancelled = false;
    async function load() {
      setLoading(true);
      setError(null);
      try {
        const rows = await apiClient.listClients(activeWorkspace!.workspace_id);
        if (!cancelled) setClients(rows);
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof ApiClientError ? err.message : "Failed to load clients.");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [activeWorkspace]);

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <h1 className="text-2xl font-semibold tracking-[-0.04em] text-[#F5F5F5]">Clients</h1>
          <p className="mt-0.5 text-sm text-[#9A9D9D]">
            Tenant-scoped client accounts for {activeWorkspace?.workspace_name ?? "your workspace"}.
          </p>
        </div>
        <Link href="/onboarding/client">
          <Button size="sm">
            <Plus className="h-4 w-4" />
            New Client
          </Button>
        </Link>
      </div>

      {error && <Alert variant="destructive">{error}</Alert>}

      <Card>
        <CardHeader>
          <CardTitle>Client directory</CardTitle>
          <CardDescription>Protected by PostgreSQL FORCE RLS and workspace RBAC</CardDescription>
        </CardHeader>
        <CardContent>
          {loading ? (
            <div className="flex items-center gap-2 py-8 text-xs text-[#9A9D9D]">
              <Loader2 className="h-4 w-4 animate-spin text-[#F5F5F5]" /> Loading clients...
            </div>
          ) : clients.length === 0 ? (
            <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-[#2E3030] bg-[#141515] py-12 text-center">
              <span className="flex h-10 w-10 items-center justify-center rounded-full border border-[#2E3030] bg-[#242525] text-[#9A9D9D]">
                <Users className="h-4 w-4" />
              </span>
              <p className="mt-3 text-sm font-medium text-[#F5F5F5]">No clients yet</p>
              <p className="mt-1 max-w-xs text-xs text-[#9A9D9D]">
                Onboard your first client to organize brand assets, publishing queues, and durable
                AI workflows.
              </p>
              <Link href="/onboarding/client" className="mt-4">
                <Button size="sm">Onboard Client</Button>
              </Link>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-[#2E3030] text-[11px] font-medium uppercase tracking-[0.06em] text-[#9A9D9D]">
                  <tr>
                    <th className="pb-3 pr-4">Name</th>
                    <th className="pb-3 pr-4">Slug</th>
                    <th className="pb-3 pr-4">Status</th>
                    <th className="pb-3">Created</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#2E3030]">
                  {clients.map((client) => (
                    <tr key={client.id} className="transition-colors hover:bg-[#202222]/50">
                      <td className="py-3 pr-4 font-medium text-[#F5F5F5]">{client.name}</td>
                      <td className="py-3 pr-4 font-mono text-xs text-[#9A9D9D]">{client.slug}</td>
                      <td className="py-3 pr-4">
                        <Badge variant={client.status === "active" ? "secondary" : "outline"}>
                          {client.status}
                        </Badge>
                      </td>
                      <td className="tabular-nums py-3 text-xs text-[#9A9D9D]">
                        {new Date(client.created_at).toLocaleDateString()}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
