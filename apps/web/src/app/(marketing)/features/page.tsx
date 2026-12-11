import type { Metadata } from "next";
import { Check } from "lucide-react";
import { Reveal } from "@/components/motion/Reveal";
import { TextReveal } from "@/components/motion/TextReveal";
import { FinalCta } from "@/components/marketing/final-cta";
import { FEATURES } from "@/data/features";

export const metadata: Metadata = {
  title: "Platform — Metuse AI",
  description:
    "Durable AI runtime, video generation, cloud editing, approval-gated publishing, and Meta Ads operations in one isolated workspace.",
};

export default function FeaturesPage() {
  return (
    <>
      <section className="mx-auto max-w-6xl px-4 pb-6 pt-14 sm:px-6 lg:pt-20">
        <p className="text-xs font-medium uppercase tracking-[0.08em] text-[#9A9D9D]">Platform</p>
        <TextReveal
          text="Everything between signal and verified execution"
          className="mt-2.5 block max-w-3xl text-4xl font-semibold leading-[1.06] tracking-[-0.04em] text-[#F5F5F5] text-balance sm:text-5xl"
        />
        <Reveal delay={0.12}>
          <p className="mt-4 max-w-2xl text-base leading-relaxed text-[#9A9D9D] sm:text-lg">
            Four connected stages carry client campaigns from the first research scan to final
            attribution — backed by checkpoints, SHA-256 approvals, and PostgreSQL RLS isolation.
          </p>
        </Reveal>
      </section>

      <section
        aria-label="Feature details"
        className="mx-auto max-w-6xl px-4 py-12 sm:px-6 lg:py-16"
      >
        <div className="grid gap-4 md:grid-cols-2">
          {FEATURES.map((feature, position) => (
            <Reveal key={feature.index} delay={(position % 2) * 0.06} className="h-full">
              <article
                id={`feature-${feature.index}`}
                className="flex h-full scroll-mt-24 flex-col rounded-xl border border-[#2E3030] bg-[#1A1B1B] p-6 sm:p-8"
              >
                <div className="flex items-center justify-between gap-4">
                  <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-[#2E3030] bg-[#242525] text-[#F5F5F5]">
                    <feature.icon className="h-4 w-4" />
                  </span>
                  <span className="font-mono text-xs text-[#6C7070]">{feature.index}</span>
                </div>
                <h2 className="mt-5 text-xl font-semibold tracking-[-0.02em] text-[#F5F5F5]">
                  {feature.title}
                </h2>
                <p className="mt-2 text-sm leading-relaxed text-[#9A9D9D]">{feature.blurb}</p>
                <ul className="mt-5 space-y-2 border-t border-[#2E3030] pt-4">
                  {feature.points.map((point) => (
                    <li key={point} className="flex items-start gap-2.5 text-sm text-[#D4D6D6]">
                      <Check className="mt-0.5 h-4 w-4 shrink-0 text-[#F5F5F5]" strokeWidth={2.5} />
                      {point}
                    </li>
                  ))}
                </ul>
              </article>
            </Reveal>
          ))}
        </div>
      </section>

      <FinalCta />
    </>
  );
}
