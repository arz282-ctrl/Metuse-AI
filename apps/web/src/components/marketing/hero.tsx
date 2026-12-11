import Link from "next/link";
import { ArrowRight, Check, ShieldCheck } from "lucide-react";
import { Reveal } from "@/components/motion/Reveal";
import { TextReveal } from "@/components/motion/TextReveal";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { MetuseMark } from "@/components/ui/metuse-logo";

const BULLETS = [
  "Tenant-isolated client workspaces enforced with PostgreSQL FORCE RLS",
  "Durable AI runs with exact SHA-256 human approval gates",
  "Unified Meta & Google OAuth, Reels publishing, and Ads operations",
];

const PIPELINE_STEPS = [
  { name: "Research & Strategy", detail: "12 signals synthesized", state: "done" },
  { name: "Creative & Video", detail: "3 Reels rendered", state: "done" },
  { name: "Approval Gate", detail: "Awaiting sign-off", state: "active" },
  { name: "Publish & Insights", detail: "Scheduled · 19:30", state: "queued" },
] as const;

const DOT: Record<(typeof PIPELINE_STEPS)[number]["state"], string> = {
  done: "bg-[#F5F5F5]",
  active: "bg-[#F5F5F5] ring-4 ring-[#F5F5F5]/15",
  queued: "bg-[#464949]",
};

export function Hero() {
  return (
    <section className="relative overflow-hidden border-b border-[#2E3030]/70">
      {/* Subtle monochrome arch watermark matching Brand Board 1 */}
      <div
        aria-hidden
        className="pointer-events-none absolute -right-24 top-8 opacity-[0.035] select-none"
      >
        <MetuseMark className="h-[360px] w-[520px] text-[#F5F5F5]" />
      </div>

      <div className="mx-auto grid max-w-6xl items-center gap-12 px-4 pb-16 pt-14 sm:px-6 lg:grid-cols-[1.08fr_0.92fr] lg:pb-24 lg:pt-24">
        <div>
          <Reveal>
            <Badge variant="secondary" className="mb-5 px-3 py-1">
              <span className="h-1.5 w-1.5 rounded-full bg-[#F5F5F5]" />
              Durable AI Operations Platform
            </Badge>
          </Reveal>

          <TextReveal
            text="One platform. Endless possibilities."
            className="block text-4xl font-semibold leading-[1.05] tracking-[-0.04em] text-[#F5F5F5] text-balance sm:text-5xl lg:text-[56px]"
          />

          <Reveal delay={0.12}>
            <p className="mt-5 max-w-xl text-base leading-relaxed text-[#9A9D9D] sm:text-lg">
              Build, connect, and scale client growth operations with Metuse. Durable AI sessions
              research, create, edit, and publish across Meta — with exact human approval on every
              external action.
            </p>
          </Reveal>

          <Reveal delay={0.2}>
            <ul className="mt-6 space-y-2.5">
              {BULLETS.map((bullet) => (
                <li key={bullet} className="flex items-start gap-2.5 text-sm text-[#D4D6D6]">
                  <span className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-[#242525] text-[#F5F5F5]">
                    <Check className="h-2.5 w-2.5" strokeWidth={2.75} />
                  </span>
                  {bullet}
                </li>
              ))}
            </ul>
          </Reveal>

          <Reveal delay={0.28}>
            <div className="mt-8 flex flex-col gap-3 sm:flex-row sm:items-center">
              <Link href="/register">
                <Button variant="pill" size="lg" className="w-full sm:w-auto">
                  Get Started
                  <ArrowRight className="h-4 w-4" />
                </Button>
              </Link>
              <Link href="/features">
                <Button variant="secondary" size="lg" className="w-full rounded-full sm:w-auto">
                  Explore Platform
                </Button>
              </Link>
            </div>
          </Reveal>
        </div>

        {/* Clean Minimal Runtime Console Preview Card */}
        <Reveal delay={0.2} y={20} className="mx-auto w-full max-w-lg lg:max-w-none">
          <div className="rounded-xl border border-[#2E3030] bg-[#1A1B1B] p-5 sm:p-6">
            <div className="flex items-center justify-between border-b border-[#2E3030] pb-4">
              <div>
                <p className="text-xs font-medium text-[#9A9D9D]">Durable Session · #0042</p>
                <p className="mt-0.5 text-sm font-semibold tracking-[-0.02em] text-[#F5F5F5]">
                  Q4 Product Launch Campaign
                </p>
              </div>
              <Badge variant="secondary">
                <span className="h-1.5 w-1.5 rounded-full bg-[#F5F5F5]" />
                Live Run
              </Badge>
            </div>

            <ol className="mt-4 space-y-1.5">
              {PIPELINE_STEPS.map((step, index) => (
                <li
                  key={step.name}
                  className="flex items-center gap-3 rounded-lg border border-transparent bg-[#141515] px-3 py-2.5 transition-colors hover:border-[#2E3030]"
                >
                  <span className={`h-2 w-2 shrink-0 rounded-full ${DOT[step.state]}`} />
                  <span className="font-mono text-[11px] text-[#6C7070]">
                    {String(index + 1).padStart(2, "0")}
                  </span>
                  <span className="text-xs font-medium text-[#F5F5F5] sm:text-sm">
                    {step.name}
                  </span>
                  <span className="ml-auto font-mono text-[11px] text-[#9A9D9D]">
                    {step.detail}
                  </span>
                </li>
              ))}
            </ol>

            <div className="mt-4 rounded-lg border border-[#2E3030] bg-[#242525]/60 p-3.5">
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-2 text-xs font-medium text-[#F5F5F5]">
                  <ShieldCheck className="h-4 w-4 shrink-0 text-[#F5F5F5]" />
                  <span>Version-bound approval required</span>
                </div>
                <span className="font-mono text-[10px] text-[#9A9D9D]">sha256:9f4c…e821</span>
              </div>
              <p className="mt-1 text-[11px] text-[#9A9D9D]">
                Instagram Reels publish & Meta Ads budget remain locked until reviewed.
              </p>
            </div>
          </div>
        </Reveal>
      </div>
    </section>
  );
}
