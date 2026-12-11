"use client";

import React, { useEffect } from "react";
import { useRouter } from "next/navigation";
import { Loader2 } from "lucide-react";
import { useAuth } from "@/lib/auth-context";
import { Alert } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

export function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const { user, loading, error, refreshSession } = useAuth();

  useEffect(() => {
    if (!loading && !user && !error) {
      router.replace("/login");
    }
  }, [loading, user, error, router]);

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#0B0C0C]">
        <div className="flex items-center gap-2.5 text-xs text-[#9A9D9D]">
          <Loader2 className="h-4 w-4 animate-spin text-[#F5F5F5]" />
          <span>Verifying workspace session…</span>
        </div>
      </div>
    );
  }

  if (error && !user) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#0B0C0C] p-4">
        <div className="w-full max-w-sm space-y-4">
          <Alert variant="destructive">{error}</Alert>
          <div className="flex gap-2">
            <Button onClick={() => void refreshSession()}>Retry connection</Button>
            <Button variant="outline" onClick={() => router.replace("/login")}>
              Sign in
            </Button>
          </div>
        </div>
      </div>
    );
  }

  if (!user) {
    return null;
  }

  return <>{children}</>;
}
