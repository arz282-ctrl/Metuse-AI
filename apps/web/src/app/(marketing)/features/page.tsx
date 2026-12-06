import type { Metadata } from "next";
import { Check } from "lucide-react";
import { Reveal } from "@/components/motion/Reveal";
import { TextReveal } from "@/components/motion/TextReveal";
import { FinalCta } from "@/components/marketing/final-cta";
import { FEATURES } from "@/data/features";

export const metadata: Metadata = {
  title: "Features — Metuse AI",
  description:
    "Research agents, video generation and cloud editing, approval-gated publishing, and ads with analytics — one connected pipeline.",
};

export default function FeaturesPage() {
  return (
    <>
      <section className="mx-auto max-w-6xl px-4 pb-4 pt-14 sm:px-6 lg:pt-20">
        <p className="text-sm font-semibold text-primary">Features</p>
        <TextReveal
          text="Everything between idea and insight"
          className="mt-2 block max-w-3xl text-4xl font-bold leading-[1.08] tracking-tight text-balance sm:text-5xl"
        />
        <Reveal delay={0.15}>
          <p className="mt-4 max-w-2xl text-base leading-relaxed text-muted-foreground sm:text-lg">
            Four connected stages carry client content from the first trend scan to the final
            report — with approvals and audit trails built in.
          </p>
        </Reveal>
      </section>

      <section aria-label="Feature details" className="mx-auto max-w-6xl px-4 py-12 sm:px-6 lg:py-16">
        <div className="grid gap-5 md:grid-cols-2">
          {FEATURES.map((feature, position) => (
            <Reveal key={feature.index} delay={(position % 2) * 0.08} className="h-full">
              <article
                id={`feature-${feature.index}`}
                className="h-full scroll-mt-24 rounded-xl border border-border bg-card p-6 sm:p-8"
              >
                <div className="flex items-center gap-4">
                  <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-primary/15 text-primary">
                    <feature.icon className="h-5 w-5" />
                  </span>
                  <div>
                    <span className="text-xs font-bold text-muted-foreground">
                      {feature.index}
                    </span>
                    <h2 className="text-xl font-bold tracking-tight">{feature.title}</h2>
                  </div>
                </div>
                <p className="mt-4 text-sm leading-relaxed text-muted-foreground sm:text-base">
                  {feature.blurb}
                </p>
                <ul className="mt-4 space-y-2 border-t border-border pt-4">
                  {feature.points.map((point) => (
                    <li key={point} className="flex items-start gap-2.5 text-sm font-medium">
                      <Check
                        className="mt-0.5 h-4 w-4 shrink-0 text-accent"
                        strokeWidth={3}
                      />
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
