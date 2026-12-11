"use client";

import React, { useMemo, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Bot,
  Building2,
  CalendarClock,
  ChevronDown,
  Clapperboard,
  Film,
  FolderKanban,
  LayoutDashboard,
  Link2,
  LogOut,
  Megaphone,
  Menu,
  Plus,
  Search,
  ShieldCheck,
  Users,
  X,
} from "lucide-react";
import { useAuth } from "@/lib/auth-context";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { MetuseLogo } from "@/components/ui/metuse-logo";
import { cn } from "@/lib/utils";

interface NavItem {
  readonly href: string;
  readonly label: string;
  readonly icon: React.ComponentType<{ className?: string }>;
}

const NAV_GROUPS: ReadonlyArray<{ readonly heading: string; readonly items: readonly NavItem[] }> = [
  {
    heading: "Workspace",
    items: [
      { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
      { href: "/clients", label: "Clients", icon: Users },
    ],
  },
  {
    heading: "AI & Studio",
    items: [
      { href: "/ai", label: "AI Runtime", icon: Bot },
      { href: "/jobs", label: "Specialists", icon: FolderKanban },
      { href: "/video", label: "Video Studio", icon: Film },
      { href: "/studio", label: "Cloud Editor", icon: Clapperboard },
    ],
  },
  {
    heading: "Growth & Meta",
    items: [
      { href: "/publishing", label: "Publishing", icon: CalendarClock },
      { href: "/ads", label: "Ads Ops", icon: Megaphone },
      { href: "/connections", label: "Connections", icon: Link2 },
    ],
  },
];

function getInitials(nameOrEmail?: string | null): string {
  const raw = (nameOrEmail ?? "").trim();
  if (!raw) return "M";
  const parts = raw.split(/[\s@._-]+/).filter(Boolean);
  if (parts.length >= 2) {
    return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
  }
  return raw.slice(0, 2).toUpperCase();
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { user, workspaces, activeWorkspace, setActiveWorkspaceId, signOut } = useAuth();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const [navFilter, setNavFilter] = useState("");

  const currentPageLabel = useMemo(() => {
    for (const group of NAV_GROUPS) {
      for (const item of group.items) {
        if (pathname === item.href || pathname.startsWith(`${item.href}/`)) {
          return item.label;
        }
      }
    }
    if (pathname.startsWith("/onboarding/workspace")) return "New Workspace";
    if (pathname.startsWith("/onboarding/client")) return "Onboard Client";
    return "Workspace";
  }, [pathname]);

  const filteredGroups = useMemo(() => {
    const q = navFilter.trim().toLowerCase();
    if (!q) return NAV_GROUPS;
    return NAV_GROUPS.map((group) => ({
      ...group,
      items: group.items.filter((item) => item.label.toLowerCase().includes(q)),
    })).filter((group) => group.items.length > 0);
  }, [navFilter]);

  async function handleSignOut() {
    setSigningOut(true);
    try {
      await signOut();
      router.replace("/login");
    } finally {
      setSigningOut(false);
    }
  }

  const initials = getInitials(user?.full_name || user?.email);

  const sidebarContent = (
    <div className="flex h-full flex-col justify-between">
      <div className="space-y-5">
        <div className="flex items-center justify-between px-1.5">
          <Link href="/dashboard" className="cursor-pointer" onClick={() => setMobileOpen(false)}>
            <MetuseLogo subtitle="Operations" />
          </Link>
          <button
            type="button"
            onClick={() => setMobileOpen(false)}
            className="cursor-pointer rounded-lg p-1.5 text-[#9A9D9D] transition-colors hover:bg-[#242525] hover:text-[#F5F5F5] lg:hidden"
            aria-label="Close navigation"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Workspace Switcher */}
        <div className="space-y-1.5 px-1">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-medium text-[#9A9D9D]">Workspace</span>
            <Link
              href="/onboarding/workspace"
              onClick={() => setMobileOpen(false)}
              className="inline-flex cursor-pointer items-center gap-0.5 text-[11px] font-medium text-[#9A9D9D] transition-colors hover:text-[#F5F5F5]"
            >
              <Plus className="h-3 w-3" />
              New
            </Link>
          </div>
          {workspaces.length > 0 ? (
            <div className="relative">
              <select
                aria-label="Select workspace"
                value={activeWorkspace?.workspace_id ?? ""}
                onChange={(e) => setActiveWorkspaceId(e.target.value)}
                className="h-9 w-full cursor-pointer appearance-none rounded-lg border border-[#2E3030] bg-[#1A1B1B] pl-3 pr-8 text-xs font-medium text-[#F5F5F5] transition-colors hover:border-[#343636] focus:border-[#9A9D9D] focus:outline-none"
              >
                {workspaces.map((ws) => (
                  <option key={ws.workspace_id} value={ws.workspace_id}>
                    {ws.workspace_name} · {ws.workspace_type}
                  </option>
                ))}
              </select>
              <ChevronDown
                aria-hidden
                className="pointer-events-none absolute right-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#9A9D9D]"
              />
            </div>
          ) : (
            <Link
              href="/onboarding/workspace"
              onClick={() => setMobileOpen(false)}
              className="flex items-center justify-center gap-1.5 rounded-lg border border-dashed border-[#343636] bg-[#1A1B1B]/60 px-3 py-2 text-xs font-medium text-[#9A9D9D] transition-colors hover:border-[#9A9D9D] hover:text-[#F5F5F5]"
            >
              <Building2 className="h-3.5 w-3.5" />
              Create workspace
            </Link>
          )}
        </div>

        {/* Grouped Minimal Navigation */}
        <nav className="space-y-4 px-1" aria-label="Primary navigation">
          {filteredGroups.map((group) => (
            <div key={group.heading} className="space-y-1">
              <p className="px-2.5 text-[10px] font-medium uppercase tracking-[0.08em] text-[#6C7070]">
                {group.heading}
              </p>
              <div className="space-y-0.5">
                {group.items.map((item) => {
                  const Icon = item.icon;
                  const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
                  return (
                    <Link
                      key={item.href}
                      href={item.href}
                      onClick={() => setMobileOpen(false)}
                      className={cn(
                        "flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] font-medium transition-colors duration-150",
                        active
                          ? "bg-[#242525] text-[#F5F5F5]"
                          : "text-[#9A9D9D] hover:bg-[#1A1B1B] hover:text-[#F5F5F5]"
                      )}
                    >
                      <Icon
                        className={cn(
                          "h-4 w-4 shrink-0",
                          active ? "text-[#F5F5F5]" : "text-[#9A9D9D]"
                        )}
                      />
                      <span className="truncate">{item.label}</span>
                    </Link>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>
      </div>

      {/* Footer Account Block */}
      <div className="space-y-2.5 border-t border-[#2E3030] pt-3.5">
        <div className="flex items-center gap-2.5 px-1.5">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-[#343636] bg-[#242525] text-xs font-semibold text-[#F5F5F5]">
            {initials}
          </span>
          <div className="min-w-0 flex-1">
            <p className="truncate text-xs font-medium text-[#F5F5F5]">
              {user?.full_name || user?.email}
            </p>
            <p className="truncate text-[11px] text-[#9A9D9D]">
              {activeWorkspace?.role_name?.replace(/_/g, " ") ?? "member"}
            </p>
          </div>
        </div>
        <Button
          variant="ghost"
          size="sm"
          className="w-full justify-start text-xs"
          onClick={handleSignOut}
          disabled={signingOut}
        >
          <LogOut className="h-3.5 w-3.5" />
          {signingOut ? "Signing out..." : "Sign out"}
        </Button>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-[#0B0C0C] text-[#F5F5F5]">
      {/* Desktop Sidebar */}
      <aside className="hidden w-60 shrink-0 border-r border-[#2E3030] bg-[#121313] p-3.5 lg:block">
        <div className="sticky top-3.5 h-[calc(100vh-1.75rem)]">{sidebarContent}</div>
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-black/70 backdrop-blur-xs"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative z-10 w-64 max-w-[85vw] border-r border-[#2E3030] bg-[#121313] p-3.5">
            {sidebarContent}
          </aside>
        </div>
      )}

      {/* Main Content Area */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-4 border-b border-[#2E3030] bg-[#0B0C0C]/88 px-4 backdrop-blur-md lg:px-8">
          <div className="flex min-w-0 items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="cursor-pointer rounded-lg p-1.5 text-[#9A9D9D] transition-colors hover:bg-[#242525] hover:text-[#F5F5F5] lg:hidden"
              aria-label="Open navigation"
            >
              <Menu className="h-5 w-5" />
            </button>
            <div className="flex min-w-0 items-center gap-2 text-sm">
              <span className="truncate text-[#9A9D9D]">
                {activeWorkspace ? activeWorkspace.workspace_name : "Setup"}
              </span>
              <span className="text-[#464949]">/</span>
              <span className="truncate font-medium text-[#F5F5F5]">{currentPageLabel}</span>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            <div className="relative hidden md:block">
              <Search
                aria-hidden
                className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#6C7070]"
              />
              <input
                type="search"
                value={navFilter}
                onChange={(e) => setNavFilter(e.target.value)}
                placeholder="Filter modules..."
                aria-label="Filter navigation modules"
                className="h-8 w-44 rounded-lg border border-[#2E3030] bg-[#1A1B1B] pl-8 pr-2.5 text-xs text-[#F5F5F5] placeholder:text-[#6C7070] transition-colors focus:border-[#464949] focus:outline-none"
              />
            </div>

            {activeWorkspace ? (
              <Link href="/onboarding/client" className="hidden sm:inline-flex">
                <Button variant="secondary" size="sm">
                  <Plus className="h-3.5 w-3.5" />
                  Client
                </Button>
              </Link>
            ) : null}

            <Badge variant="outline" className="hidden sm:inline-flex">
              <ShieldCheck className="h-3 w-3 text-[#F5F5F5]" />
              RLS Isolated
            </Badge>

            <span
              aria-hidden
              className="flex h-7 w-7 items-center justify-center rounded-full border border-[#343636] bg-[#242525] text-[11px] font-semibold text-[#F5F5F5]"
            >
              {initials}
            </span>
          </div>
        </header>

        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
          {children}
        </main>
      </div>
    </div>
  );
}
