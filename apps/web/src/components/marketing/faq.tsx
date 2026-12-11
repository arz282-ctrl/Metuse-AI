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
        label="FAQ"
        title={<span id="faq-heading">Common questions</span>}
      />
      <div className="mt-10 grid gap-3 lg:grid-cols-2">
        {FAQS.map((faq, position) => (
          <Reveal key={faq.question} delay={(position % 2) * 0.06}>
            <details className="group rounded-xl border border-[#2E3030] bg-[#1A1B1B] p-5 transition-colors hover:border-[#343636]">
              <summary className="flex cursor-pointer list-none items-start justify-between gap-4 text-left text-sm font-medium text-[#F5F5F5] [&::-webkit-details-marker]:hidden">
                {faq.question}
                <Plus className="mt-0.5 h-4 w-4 shrink-0 text-[#9A9D9D] transition-transform duration-150 group-open:rotate-45 group-open:text-[#F5F5F5]" />
              </summary>
              <p className="mt-3 text-sm leading-relaxed text-[#9A9D9D]">{faq.answer}</p>
            </details>
          </Reveal>
        ))}
      </div>
    </section>
  );
}
