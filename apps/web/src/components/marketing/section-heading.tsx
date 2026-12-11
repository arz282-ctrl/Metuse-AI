import type { ReactNode } from "react";
import { Reveal } from "@/components/motion/Reveal";

type SectionHeadingProps = {
  label: string;
  title: ReactNode;
  description?: string;
};

export function SectionHeading({ label, title, description }: SectionHeadingProps) {
  return (
    <Reveal className="max-w-2xl">
      <p className="text-xs font-medium uppercase tracking-[0.08em] text-[#9A9D9D]">{label}</p>
      <h2 className="mt-2.5 text-3xl font-semibold tracking-[-0.04em] text-[#F5F5F5] text-balance sm:text-4xl">
        {title}
      </h2>
      {description && (
        <p className="mt-3 text-sm leading-relaxed text-[#9A9D9D] sm:text-base">{description}</p>
      )}
    </Reveal>
  );
}
