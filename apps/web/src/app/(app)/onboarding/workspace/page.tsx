"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { Building2, Loader2, User } from "lucide-react";
import { apiClient, ApiClientError } from "@/lib/api-client";
import { useAuth } from "@/lib/auth-context";
import type { WorkspaceType } from "@/lib/types";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input, Label } from "@/components/ui/input";
import { Alert } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

export default function WorkspaceOnboardingPage() {
  const router = useRouter();
  const { refreshSession, setActiveWorkspaceId } = useAuth();
  const [name, setName] = useState("");
  const [workspaceType, setWorkspaceType] = useState<WorkspaceType>("agency");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const ws = await apiClient.createWorkspace({
        name: name.trim(),
        workspace_type: workspaceType,
      });
      setActiveWorkspaceId(ws.id);
      await refreshSession();
      router.replace("/dashboard");
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : "Failed to create workspace.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="mx-auto max-w-lg py-6">
      <Card>
        <CardHeader>
          <CardTitle className="text-lg">Create a workspace</CardTitle>
          <CardDescription>
            Every workspace enforces strict PostgreSQL row-level isolation across sessions, blobs,
            and Meta connections.
          </CardDescription>
        </CardHeader>

        <form onSubmit={handleSubmit}>
          <CardContent className="space-y-5">
            {error && <Alert variant="destructive">{error}</Alert>}

            <div className="grid gap-3 sm:grid-cols-2">
              <button
                type="button"
                onClick={() => setWorkspaceType("agency")}
                className={cn(
                  "cursor-pointer rounded-xl border p-4 text-left transition-colors duration-150",
                  workspaceType === "agency"
                    ? "border-[#F5F5F5] bg-[#242525]"
                    : "border-[#2E3030] bg-[#141515] hover:border-[#343636]"
                )}
              >
                <Building2 className="h-4 w-4 text-[#F5F5F5]" />
                <p className="mt-2.5 text-sm font-semibold text-[#F5F5F5]">Agency</p>
                <p className="mt-1 text-xs leading-relaxed text-[#9A9D9D]">
                  Multi-client workspace with team roles and client reviewers.
                </p>
              </button>

              <button
                type="button"
                onClick={() => setWorkspaceType("creator")}
                className={cn(
                  "cursor-pointer rounded-xl border p-4 text-left transition-colors duration-150",
                  workspaceType === "creator"
                    ? "border-[#F5F5F5] bg-[#242525]"
                    : "border-[#2E3030] bg-[#141515] hover:border-[#343636]"
                )}
              >
                <User className="h-4 w-4 text-[#F5F5F5]" />
                <p className="mt-2.5 text-sm font-semibold text-[#F5F5F5]">Creator</p>
                <p className="mt-1 text-xs leading-relaxed text-[#9A9D9D]">
                  Solo personal brand with an auto-provisioned brand profile.
                </p>
              </button>
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="workspaceName">Workspace name</Label>
              <Input
                id="workspaceName"
                required
                placeholder={
                  workspaceType === "agency" ? "Northstar Growth Studio" : "Alex Creates"
                }
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </div>
          </CardContent>

          <CardFooter className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => router.back()}>
              Cancel
            </Button>
            <Button type="submit" disabled={submitting}>
              {submitting ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Creating...
                </>
              ) : (
                "Create workspace"
              )}
            </Button>
          </CardFooter>
        </form>
      </Card>
    </div>
  );
}
