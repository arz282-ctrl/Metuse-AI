import { Plus } from "lucide-react";
import { Reveal } from "@/components/motion/Reveal";
import { SectionHeading } from "@/components/marketing/section-heading";
import { FAQS } from "@/data/faqs";

export function Faq() {
  return (
    <section
      aria-labelledby="faq-heading"
      id="faq"
      className="mx-auto max-w-6xl scroll-mt-20 px-4 py-16 sm:px-6 lg:py-24"
    >
      <SectionHeading
        label="Questions"
        title={<span id="faq-heading">Everything agencies ask first</span>}
      />
      <div className="mt-10 grid gap-4 lg:grid-cols-2">
        {FAQS.map((faq, position) => (
          <Reveal key={faq.question} delay={(position % 2) * 0.08}>
            <details className="group rounded-xl border border-border bg-card p-5 sm:p-6">
              <summary className="flex cursor-pointer list-none items-start justify-between gap-4 text-left font-bold [&::-webkit-details-marker]:hidden">
                {faq.question}
                <Plus className="mt-0.5 h-5 w-5 shrink-0 text-primary transition-transform duration-200 group-open:rotate-45" />
              </summary>
              <p className="mt-3 text-sm leading-relaxed text-muted-foreground">{faq.answer}</p>
            </details>
          </Reveal>
        ))}
      </div>
    </section>
  );
}
