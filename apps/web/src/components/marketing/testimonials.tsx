import { Reveal } from "@/components/motion/Reveal";
import { SectionHeading } from "@/components/marketing/section-heading";
import { TESTIMONIALS } from "@/data/testimonials";

export function Testimonials() {
  if (TESTIMONIALS.length === 0) {
    return null;
  }
  return (
    <section
      aria-labelledby="testimonials-heading"
      className="border-y border-[#2E3030] bg-[#121313]"
    >
      <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6 lg:py-24">
        <SectionHeading
          label="Operators"
          title={<span id="testimonials-heading">Teams ship faster with Metuse</span>}
        />
        <div className="mt-10 grid gap-4 md:grid-cols-3">
          {TESTIMONIALS.map((item, position) => (
            <Reveal key={item.name} delay={position * 0.08} className="h-full">
              <figure className="flex h-full flex-col rounded-xl border border-[#2E3030] bg-[#1A1B1B] p-6">
                <blockquote className="flex-1 text-sm leading-relaxed text-[#D4D6D6]">
                  &ldquo;{item.quote}&rdquo;
                </blockquote>
                <figcaption className="mt-4 border-t border-[#2E3030] pt-3.5">
                  <p className="text-sm font-medium text-[#F5F5F5]">{item.name}</p>
                  <p className="text-xs text-[#9A9D9D]">{item.role}</p>
                </figcaption>
              </figure>
            </Reveal>
          ))}
        </div>
      </div>
    </section>
  );
}
