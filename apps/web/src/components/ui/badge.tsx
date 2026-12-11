import * as React from "react";
import { cn } from "@/lib/utils";

export function Badge({
  className,
  variant = "default",
  ...props
}: React.HTMLAttributes<HTMLSpanElement> & {
  variant?: "default" | "secondary" | "outline" | "success" | "destructive";
}) {
  const styles = {
    default: "border-transparent bg-[#F5F5F5] text-[#0B0C0C]",
    secondary: "border-[#2E3030] bg-[#242525] text-[#F5F5F5]",
    outline: "border-[#343636] bg-transparent text-[#9A9D9D]",
    success: "border-[#343636] bg-[#242525] text-[#F5F5F5]",
    destructive: "border-[#E5484D]/40 bg-[#E5484D]/15 text-[#FF8B8E]",
  }[variant];

  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium leading-tight tracking-tight",
        styles,
        className
      )}
      {...props}
    />
  );
}

export function Alert({
  className,
  variant = "default",
  ...props
}: React.HTMLAttributes<HTMLDivElement> & { variant?: "default" | "destructive" }) {
  return (
    <div
      role="alert"
      className={cn(
        "rounded-xl border px-4 py-3 text-sm leading-relaxed",
        variant === "destructive"
          ? "border-[#E5484D]/40 bg-[#E5484D]/12 text-[#FFB2B5]"
          : "border-[#2E3030] bg-[#1A1B1B] text-[#F5F5F5]",
        className
      )}
      {...props}
    />
  );
}
