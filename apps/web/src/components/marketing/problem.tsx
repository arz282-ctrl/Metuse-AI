import { Reveal } from "@/components/motion/Reveal";
import { SectionHeading } from "@/components/marketing/section-heading";

const PAINS = [
  {
    index: "01",
    title: "Fragmented briefs and lost context",
    body: "Trends, brand rules, and client edits scatter across tabs and chat threads with no durable memory.",
  },
  {
    index: "02",
    title: "Unchecked automation risk",
    body: "Generic AI tools either do nothing consequential or risk publishing unapproved copy and ad spend.",
  },
  {
    index: "03",
    title: "Manual publishing & reporting toil",
    body: "Exporting, uploading, scheduling, and reconciling campaign metrics steals hours from every client account.",
  },
];

export function Problem() {
  return (
    <section
      aria-labelledby="problem-heading"
      className="mx-auto max-w-6xl px-4 py-16 sm:px-6 lg:py-24"
    >
      <SectionHeading
        label="Why Metuse"
        title={<span id="problem-heading">Built for accountable AI operations</span>}
        description="Replace disconnected scripts and manual handoffs with one tenant-isolated, approval-gated system of record."
      />
      <div className="mt-10 divide-y divide-[#2E3030] border-y border-[#2E3030]">
        {PAINS.map((pain, position) => (
          <Reveal key={pain.index} delay={position * 0.06}>
            <div className="grid gap-2 py-7 sm:grid-cols-[4rem_1fr_1.2fr] sm:items-baseline sm:gap-6">
              <span className="font-mono text-xs font-medium text-[#9A9D9D]">{pain.index}</span>
              <h3 className="text-lg font-semibold tracking-[-0.02em] text-[#F5F5F5]">
                {pain.title}
              </h3>
              <p className="text-sm leading-relaxed text-[#9A9D9D]">{pain.body}</p>
            </div>
          </Reveal>
        ))}
      </div>
    </section>
  );
}
