import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { Reveal } from "@/components/motion/Reveal";
import { SectionHeading } from "@/components/marketing/section-heading";
import { FEATURES } from "@/data/features";

export function FeaturesList() {
  return (
    <section
      aria-labelledby="features-heading"
      className="border-y border-border bg-card"
    >
      <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6 lg:py-24">
        <div className="flex flex-wrap items-end justify-between gap-6">
          <SectionHeading
            label="What Metuse does"
            title={<span id="features-heading">One workspace, entire pipeline</span>}
            description="Four connected stages replace the patchwork of tools, tabs, and manual handoffs."
          />
          <Reveal delay={0.1}>
            <Link
              href="/features"
              className="inline-flex items-center gap-1.5 rounded-md text-sm font-bold text-primary underline-offset-4 hover:underline"
            >
              Explore all features
              <ArrowRight className="h-4 w-4" />
            </Link>
          </Reveal>
        </div>
        <div className="mt-10 grid gap-px overflow-hidden rounded-xl border border-border bg-border sm:grid-cols-2">
          {FEATURES.map((feature, position) => (
            <Reveal key={feature.index} delay={(position % 2) * 0.08} className="bg-card">
              <article className="flex h-full gap-4 p-6 sm:p-8">
                <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-primary/15 text-primary">
                  <feature.icon className="h-5 w-5" />
                </span>
                <span>
                  <span className="text-xs font-bold text-muted-foreground">{feature.index}</span>
                  <h3 className="mt-1 text-lg font-bold tracking-tight">{feature.title}</h3>
                  <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground">
                    {feature.blurb}
                  </p>
                </span>
              </article>
            </Reveal>
          ))}
        </div>
      </div>
    </section>
  );
}
