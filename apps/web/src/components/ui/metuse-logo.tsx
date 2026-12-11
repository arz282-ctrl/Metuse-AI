import * as React from "react";
import { cn } from "@/lib/utils";

/**
 * Official Metuse interlocking dual-arch ribbon mark ("M" wave) from Brand Board 1.
 */
export function MetuseMark({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 36 24"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
      className={cn("h-5 w-7 shrink-0", className)}
    >
      {/* Left arch */}
      <path
        d="M3.25 19.5L8.9 6.6C10.15 3.75 14.15 3.75 15.4 6.6L21.15 19.5"
        stroke="currentColor"
        strokeWidth="3.1"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      {/* Right interlocking arch */}
      <path
        d="M14.85 19.5L20.6 6.6C21.85 3.75 25.85 3.75 27.1 6.6L32.75 19.5"
        stroke="currentColor"
        strokeWidth="3.1"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function MetuseLogo({
  className,
  markClassName,
  textClassName,
  subtitle,
}: {
  className?: string;
  markClassName?: string;
  textClassName?: string;
  subtitle?: string;
}) {
  return (
    <span className={cn("inline-flex items-center gap-2.5", className)}>
      <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-[#2E3030] bg-[#1A1B1B] text-[#F5F5F5]">
        <MetuseMark className={cn("h-4 w-5", markClassName)} />
      </span>
      <span className="flex flex-col leading-none">
        <span
          className={cn(
            "text-[15px] font-semibold tracking-[-0.03em] text-[#F5F5F5]",
            textClassName
          )}
        >
          Metuse
        </span>
        {subtitle ? (
          <span className="mt-1 text-[11px] font-normal tracking-normal text-[#9A9D9D]">
            {subtitle}
          </span>
        ) : null}
      </span>
    </span>
  );
}
