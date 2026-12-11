"use client";

import React, { useState } from "react";
import { Loader2 } from "lucide-react";
import { apiClient, ApiClientError } from "@/lib/api-client";
import type { SocialProvider } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Alert } from "@/components/ui/badge";

const PROVIDER_LABEL: Record<SocialProvider, string> = {
  meta: "Continue with Meta",
  google: "Continue with Google",
};

function ProviderGlyph({ provider }: { provider: SocialProvider }) {
  if (provider === "meta") {
    return (
      <svg viewBox="0 0 24 24" fill="none" aria-hidden="true" className="h-4 w-4 shrink-0">
        <path
          d="M4.2 14.8C4.2 11.4 6.3 7.5 9.1 7.5C11.1 7.5 12.6 9.4 14.3 12.1C15.6 14.2 16.7 15.5 18 15.5C19.2 15.5 20 14.4 20 12.8C20 10.6 18.6 8.3 16.8 8.3C15.5 8.3 14.4 9.3 13.4 10.8"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
        />
        <path
          d="M11.6 13.4C10.5 15 9.4 16.2 7.8 16.2C5.6 16.2 4.2 14.8 4.2 14.8"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
        />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 24 24" fill="none" aria-hidden="true" className="h-4 w-4 shrink-0">
      <path
        d="M20.4 12.2c0-.7-.1-1.3-.2-1.9H12v3.6h4.7c-.2 1.1-.8 2.1-1.8 2.7v2.2h2.9c1.7-1.6 2.6-3.9 2.6-6.6Z"
        fill="currentColor"
      />
      <path
        d="M12 20.8c2.4 0 4.4-.8 5.8-2.1l-2.9-2.2c-.8.5-1.8.9-2.9.9-2.3 0-4.2-1.5-4.9-3.6H4.1v2.3c1.5 2.9 4.5 4.7 7.9 4.7Z"
        fill="currentColor"
        fillOpacity="0.82"
      />
      <path
        d="M7.1 13.8c-.2-.5-.3-1.1-.3-1.8s.1-1.3.3-1.8V7.9H4.1C3.5 9.1 3.2 10.5 3.2 12s.3 2.9.9 4.1l3-2.3Z"
        fill="currentColor"
        fillOpacity="0.65"
      />
      <path
        d="M12 6.6c1.3 0 2.5.4 3.4 1.3l2.5-2.5C16.4 4 14.4 3.2 12 3.2c-3.4 0-6.4 1.8-7.9 4.7l3 2.3c.7-2.1 2.6-3.6 4.9-3.6Z"
        fill="currentColor"
        fillOpacity="0.9"
      />
    </svg>
  );
}

export function SocialLoginButtons({ mode }: { mode: "signin" | "signup" }) {
  const [busy, setBusy] = useState<SocialProvider | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function handleStart(provider: SocialProvider) {
    setBusy(provider);
    setError(null);
    try {
      const start = await apiClient.socialStart(provider);
      window.location.assign(start.authorization_url);
    } catch (err) {
      setError(
        err instanceof ApiClientError
          ? err.message
          : `${PROVIDER_LABEL[provider]} failed to start.`
      );
      setBusy(null);
    }
  }

  return (
    <div className="space-y-2">
      {error && <Alert variant="destructive">{error}</Alert>}
      {(Object.keys(PROVIDER_LABEL) as SocialProvider[]).map((provider) => (
        <Button
          key={provider}
          type="button"
          variant="secondary"
          className="w-full"
          disabled={busy !== null}
          onClick={() => void handleStart(provider)}
        >
          {busy === provider ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <ProviderGlyph provider={provider} />
          )}
          {mode === "signup"
            ? PROVIDER_LABEL[provider].replace("Continue", "Sign up")
            : PROVIDER_LABEL[provider]}
        </Button>
      ))}
    </div>
  );
}
