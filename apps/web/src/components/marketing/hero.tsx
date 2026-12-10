import Link from "next/link";
import { ArrowRight, BellRing, CalendarClock, Check } from "lucide-react";
import { Reveal } from "@/components/motion/Reveal";
import { TextReveal } from "@/components/motion/TextReveal";
import { Button } from "@/components/ui/button";

const BULLETS = [
  "Client workspaces with isolated data",
  "Human approval before anything publishes",
  "Live Meta and Google connections",
];

const PIPELINE_STEPS = [
  { name: "Research", detail: "12 trends scanned", state: "done" },
  { name: "Draft", detail: "3 Reels ready", state: "done" },
  { name: "Approval", detail: "2 pending review", state: "active" },
  { name: "Publish", detail: "Queued for 19:30", state: "queued" },
] as const;

const DOT: Record<(typeof PIPELINE_STEPS)[number]["state"], string> = {
  done: "bg-neutral-900",
  active: "bg-neutral-500",
  queued: "bg-neutral-300",
};

export function Hero() {
  return (
    <section className="overflow-hidden">
      <div className="mx-auto grid max-w-6xl items-center gap-12 px-4 pb-16 pt-14 sm:px-6 lg:grid-cols-[0.95fr_1.05fr] lg:pb-24 lg:pt-20">
        <div className="lg:order-2">
          <TextReveal
            text="The AI workspace for agency content"
            className="block text-4xl font-bold leading-[1.08] tracking-tight text-balance sm:text-5xl lg:text-6xl"
          />
          <Reveal delay={0.15}>
            <p className="mt-5 max-w-xl text-base leading-relaxed text-muted-foreground sm:text-lg">
              Metuse AI researches trends, drafts videos and copy, publishes to Instagram and
              Facebook, and reports what worked — with your approval on everything that ships.
            </p>
          </Reveal>
          <Reveal delay={0.25}>
            <ul className="mt-6 space-y-2.5">
              {BULLETS.map((bullet) => (
                <li key={bullet} className="flex items-start gap-2.5 text-sm font-medium">
                  <Check className="mt-0.5 h-4 w-4 shrink-0 text-neutral-200" strokeWidth={3} />
                  {bullet}
                </li>
              ))}
            </ul>
          </Reveal>
          <Reveal delay={0.35}>
            <div className="mt-8 flex flex-col gap-3 sm:flex-row sm:items-center">
              <Link href="/register">
                <Button size="lg" className="w-full bg-white text-black hover:bg-neutral-200 sm:w-auto">
                  Start free
                  <ArrowRight className="h-4 w-4" />
                </Button>
              </Link>
              <Link
                href="/#how-it-works"
                className="rounded-md px-2 py-2 text-center text-sm font-semibold text-primary underline-offset-4 hover:underline"
              >
                See how it works
              </Link>
            </div>
          </Reveal>
        </div>

        <Reveal delay={0.25} y={32} className="relative mx-auto w-full max-w-md lg:order-1 lg:max-w-none">
          <div aria-hidden className="relative">
            <div className="rounded-xl border border-border bg-card p-5 shadow-[0_24px_60px_-24px_rgba(30,27,75,0.25)]">
              <div className="flex items-center justify-between">
                <p className="text-sm font-bold">Today&apos;s pipeline</p>
                <span className="rounded-full bg-accent/15 px-2.5 py-1 text-[11px] font-bold uppercase tracking-wide text-accent">
                  Live
                </span>
              </div>
              <ol className="mt-4 space-y-1">
                {PIPELINE_STEPS.map((step, index) => (
                  <li
                    key={step.name}
                    className="flex items-center gap-3 rounded-lg px-2 py-2.5 odd:bg-muted/50"
                  >
                    <span className={`h-2 w-2 shrink-0 rounded-full ${DOT[step.state]}`} />
                    <span className="text-xs font-bold text-muted-foreground">
                      {String(index + 1).padStart(2, "0")}
                    </span>
                    <span className="text-sm font-semibold">{step.name}</span>
                    <span className="ml-auto text-xs text-muted-foreground">{step.detail}</span>
                  </li>
                ))}
              </ol>
              <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-neutral-200">
                <div className="h-full w-3/5 rounded-full bg-neutral-900" />
              </div>
            </div>

            <Reveal
              delay={0.55}
              y={16}
              className="absolute -left-3 top-16 sm:-left-8"
            >
              <div className="flex items-center gap-2.5 rounded-xl border border-border bg-card px-3.5 py-3 shadow-lg">
                <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-neutral-900 text-white">
                  <BellRing className="h-4 w-4" />
                </span>
                <span>
                  <span className="block text-xs font-bold">Approval requested</span>
                  <span className="block text-[11px] text-muted-foreground">2 items waiting</span>
                </span>
              </div>
            </Reveal>

            <Reveal delay={0.7} y={16} className="absolute -bottom-5 right-4 sm:-right-2">
              <div className="flex items-center gap-2 rounded-full border border-border bg-card py-2 pl-2.5 pr-4 shadow-lg">
                <CalendarClock className="h-4 w-4 text-accent" />
                <span className="text-xs font-bold">Scheduled · 19:30</span>
              </div>
            </Reveal>
          </div>
        </Reveal>
      </div>
    </section>
  );
}
