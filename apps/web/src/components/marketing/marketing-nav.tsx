"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowRight, Menu, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { MetuseLogo } from "@/components/ui/metuse-logo";
import { useAuth } from "@/lib/auth-context";

const LINKS = [
  { href: "/features", label: "Platform" },
  { href: "/#how-it-works", label: "Workflow" },
  { href: "/#faq", label: "FAQ" },
];

export function MarketingNav() {
  const [open, setOpen] = useState(false);
  const { user, loading } = useAuth();
  const signedIn = !loading && user !== null;

  useEffect(() => {
    if (!open) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") setOpen(false);
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open]);

  return (
    <header className="sticky top-0 z-40 border-b border-[#2E3030]/80 bg-[#0B0C0C]/85 backdrop-blur-md">
      <nav
        aria-label="Marketing"
        className="mx-auto flex h-16 max-w-6xl items-center justify-between px-4 sm:px-6"
      >
        <Link href="/" className="cursor-pointer" aria-label="Metuse home">
          <MetuseLogo />
        </Link>

        <div className="hidden items-center gap-1 md:flex">
          {LINKS.map((link) => (
            <Link
              key={link.href}
              href={link.href}
              className="rounded-lg px-3 py-1.5 text-sm font-medium text-[#9A9D9D] transition-colors duration-150 hover:bg-[#1A1B1B] hover:text-[#F5F5F5]"
            >
              {link.label}
            </Link>
          ))}
        </div>

        <div className="hidden items-center gap-2.5 md:flex">
          {signedIn ? (
            <Link href="/dashboard">
              <Button variant="pill" size="sm">
                Go to Dashboard
                <ArrowRight className="h-3.5 w-3.5" />
              </Button>
            </Link>
          ) : (
            <>
              <Link href="/login">
                <Button variant="ghost" size="sm">
                  Sign in
                </Button>
              </Link>
              <Link href="/register">
                <Button variant="pill" size="sm">
                  Get Started
                  <ArrowRight className="h-3.5 w-3.5" />
                </Button>
              </Link>
            </>
          )}
        </div>

        <button
          type="button"
          className="cursor-pointer rounded-lg p-2 text-[#9A9D9D] transition-colors hover:bg-[#1A1B1B] hover:text-[#F5F5F5] md:hidden"
          aria-expanded={open}
          aria-label={open ? "Close menu" : "Open menu"}
          onClick={() => setOpen((value) => !value)}
        >
          {open ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
        </button>
      </nav>

      {open && (
        <div className="border-t border-[#2E3030] bg-[#0B0C0C] px-4 pb-5 pt-2 md:hidden">
          {LINKS.map((link) => (
            <Link
              key={link.href}
              href={link.href}
              onClick={() => setOpen(false)}
              className="block rounded-lg px-3 py-2.5 text-sm font-medium text-[#9A9D9D] transition-colors hover:bg-[#1A1B1B] hover:text-[#F5F5F5]"
            >
              {link.label}
            </Link>
          ))}
          <div className="mt-3 flex gap-2">
            {signedIn ? (
              <Link href="/dashboard" className="flex-1" onClick={() => setOpen(false)}>
                <Button variant="pill" className="w-full">
                  Go to Dashboard
                </Button>
              </Link>
            ) : (
              <>
                <Link href="/login" className="flex-1" onClick={() => setOpen(false)}>
                  <Button variant="outline" className="w-full">
                    Sign in
                  </Button>
                </Link>
                <Link href="/register" className="flex-1" onClick={() => setOpen(false)}>
                  <Button variant="pill" className="w-full">
                    Get Started
                  </Button>
                </Link>
              </>
            )}
          </div>
        </div>
      )}
    </header>
  );
}
