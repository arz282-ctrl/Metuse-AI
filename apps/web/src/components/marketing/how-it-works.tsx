import { Reveal } from "@/components/motion/Reveal";
import { SectionHeading } from "@/components/marketing/section-heading";

const STEPS = [
  {
    index: "01",
    title: "Connect",
    body: "Link Meta Business assets and Google sign-in via guided OAuth. Tokens remain encrypted in a persistent vault per workspace.",
  },
  {
    index: "02",
    title: "Orchestrate",
    body: "Durable AI sessions research, write, generate video scenes, and assemble Ucuts cloud edits with checkpoint recovery.",
  },
  {
    index: "03",
    title: "Approve & Ship",
    body: "Review exact version-bound diffs. Once approved, Metuse publishes Reels, manages Ads budgets, and syncs live performance.",
  },
];

export function HowItWorks() {
  return (
    <section
      aria-labelledby="how-heading"
      id="how-it-works"
      className="mx-auto max-w-6xl scroll-mt-20 px-4 py-16 sm:px-6 lg:py-24"
    >
      <SectionHeading
        label="Workflow"
        title={<span id="how-heading">Connect. Automate. Grow.</span>}
        description="Three deterministic steps from workspace creation to approved, measured execution."
      />
      <ol className="mt-10 grid gap-4 md:grid-cols-3">
        {STEPS.map((step, position) => (
          <Reveal key={step.index} delay={position * 0.08} className="h-full">
            <li className="flex h-full flex-col rounded-xl border border-[#2E3030] bg-[#1A1B1B] p-6">
              <span className="inline-flex h-8 w-8 items-center justify-center rounded-full border border-[#343636] bg-[#242525] font-mono text-xs font-medium text-[#F5F5F5]">
                {step.index}
              </span>
              <h3 className="mt-5 text-base font-semibold tracking-[-0.02em] text-[#F5F5F5]">
                {step.title}
              </h3>
              <p className="mt-2 text-sm leading-relaxed text-[#9A9D9D]">{step.body}</p>
            </li>
          </Reveal>
        ))}
      </ol>
    </section>
  );
}
