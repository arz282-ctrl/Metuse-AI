import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { Reveal } from "@/components/motion/Reveal";
import { SectionHeading } from "@/components/marketing/section-heading";
import { FEATURES } from "@/data/features";

export function FeaturesList() {
  return (
    <section
      aria-labelledby="features-heading"
      className="border-y border-[#2E3030] bg-[#121313]"
    >
      <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6 lg:py-24">
        <div className="flex flex-wrap items-end justify-between gap-6">
          <SectionHeading
            label="Capabilities"
            title={<span id="features-heading">One workspace, entire pipeline</span>}
            description="Four connected stages carry every campaign from research to verified execution."
          />
          <Reveal delay={0.08}>
            <Link
              href="/features"
              className="inline-flex items-center gap-1.5 text-sm font-medium text-[#F5F5F5] transition-colors hover:text-[#9A9D9D]"
            >
              View full platform
              <ArrowRight className="h-4 w-4" />
            </Link>
          </Reveal>
        </div>

        <div className="mt-10 grid gap-4 sm:grid-cols-2">
          {FEATURES.map((feature, position) => (
            <Reveal key={feature.index} delay={(position % 2) * 0.06}>
              <article className="flex h-full flex-col justify-between rounded-xl border border-[#2E3030] bg-[#1A1B1B] p-6 transition-colors duration-150 hover:border-[#343636] sm:p-7">
                <div>
                  <div className="flex items-center justify-between">
                    <span className="flex h-10 w-10 items-center justify-center rounded-lg border border-[#2E3030] bg-[#242525] text-[#F5F5F5]">
                      <feature.icon className="h-4 w-4" />
                    </span>
                    <span className="font-mono text-xs text-[#6C7070]">{feature.index}</span>
                  </div>
                  <h3 className="mt-5 text-lg font-semibold tracking-[-0.02em] text-[#F5F5F5]">
                    {feature.title}
                  </h3>
                  <p className="mt-2 text-sm leading-relaxed text-[#9A9D9D]">{feature.blurb}</p>
                </div>
              </article>
            </Reveal>
          ))}
        </div>
      </div>
    </section>
  );
}
