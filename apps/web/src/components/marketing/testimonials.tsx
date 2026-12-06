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
      className="border-y border-border bg-card"
    >
      <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6 lg:py-24">
        <SectionHeading
          label="Loved by operators"
          title={<span id="testimonials-heading">Teams ship faster with Metuse</span>}
        />
        <div className="mt-10 grid gap-5 md:grid-cols-3">
          {TESTIMONIALS.map((item, position) => (
            <Reveal key={item.name} delay={position * 0.1} className="h-full">
              <figure className="flex h-full flex-col rounded-xl border border-border bg-background p-6">
                <blockquote className="flex-1 text-sm leading-relaxed">
                  &ldquo;{item.quote}&rdquo;
                </blockquote>
                <figcaption className="mt-4">
                  <p className="text-sm font-bold">{item.name}</p>
                  <p className="text-xs text-muted-foreground">{item.role}</p>
                </figcaption>
              </figure>
            </Reveal>
          ))}
        </div>
      </div>
    </section>
  );
}
