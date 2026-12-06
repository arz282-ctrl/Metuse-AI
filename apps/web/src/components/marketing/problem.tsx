import { Reveal } from "@/components/motion/Reveal";
import { SectionHeading } from "@/components/marketing/section-heading";

const PAINS = [
  {
    index: "01",
    title: "Ideas live in chats and docs",
    body: "Trends, briefs, and feedback scatter across tools. Nobody knows what to make next.",
  },
  {
    index: "02",
    title: "Publishing is manual toil",
    body: "Copy, export, upload, caption, schedule — repeated for every client, every day.",
  },
  {
    index: "03",
    title: "Reporting eats Fridays",
    body: "Screenshots and spreadsheets instead of answers about what actually worked.",
  },
];

export function Problem() {
  return (
    <section aria-labelledby="problem-heading" className="mx-auto max-w-6xl px-4 py-16 sm:px-6 lg:py-24">
      <SectionHeading
        label="The problem"
        title={<span id="problem-heading">Agencies stall on content operations</span>}
      />
      <div className="mt-10 divide-y divide-border border-y border-border">
        {PAINS.map((pain, position) => (
          <Reveal key={pain.index} delay={position * 0.08}>
            <div className="grid gap-2 py-7 sm:grid-cols-[4rem_1fr_1.2fr] sm:items-baseline sm:gap-6">
              <span className="text-sm font-bold text-primary">{pain.index}</span>
              <h3 className="text-lg font-bold tracking-tight sm:text-xl">{pain.title}</h3>
              <p className="text-sm leading-relaxed text-muted-foreground sm:text-base">
                {pain.body}
              </p>
            </div>
          </Reveal>
        ))}
      </div>
    </section>
  );
}
