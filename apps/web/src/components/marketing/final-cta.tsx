import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { Reveal } from "@/components/motion/Reveal";
import { Button } from "@/components/ui/button";

export function FinalCta() {
  return (
    <section
      aria-labelledby="cta-heading"
      className="mx-auto max-w-6xl px-4 pb-16 sm:px-6 lg:pb-24"
    >
      <Reveal>
        <div className="rounded-2xl border border-[#2E3030] bg-[#1A1B1B] px-6 py-14 text-center sm:px-12 sm:py-16">
          <p className="text-xs font-medium uppercase tracking-[0.08em] text-[#9A9D9D]">
            Ready to launch
          </p>
          <h2
            id="cta-heading"
            className="mx-auto mt-3 max-w-2xl text-3xl font-semibold tracking-[-0.04em] text-[#F5F5F5] text-balance sm:text-4xl"
          >
            Build smarter with Metuse.
          </h2>
          <p className="mx-auto mt-3 max-w-lg text-sm leading-relaxed text-[#9A9D9D] sm:text-base">
            Create an isolated workspace, connect your channels, and run your first durable AI
            session in minutes.
          </p>
          <div className="mt-8 flex justify-center">
            <Link href="/register">
              <Button variant="pill" size="lg">
                Get Started
                <ArrowRight className="h-4 w-4" />
              </Button>
            </Link>
          </div>
          <p className="mt-4 text-xs text-[#6C7070]">Free workspace · No credit card required</p>
        </div>
      </Reveal>
    </section>
  );
}
