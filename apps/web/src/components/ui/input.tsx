import * as React from "react";
import { cn } from "@/lib/utils";

export const Input = React.forwardRef<
  HTMLInputElement,
  React.InputHTMLAttributes<HTMLInputElement>
>(({ className, type, ...props }, ref) => (
  <input
    ref={ref}
    type={type}
    className={cn(
      "flex h-9 w-full rounded-lg border border-[#2E3030] bg-[#121313] px-3 py-1.5 text-sm text-[#F5F5F5] transition-[border-color,box-shadow,background-color] duration-150 placeholder:text-[#6C7070] hover:border-[#343636] focus-visible:border-[#9A9D9D] focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[#9A9D9D]/50 disabled:cursor-not-allowed disabled:opacity-50",
      className
    )}
    {...props}
  />
));
Input.displayName = "Input";

export function Label({ className, ...props }: React.LabelHTMLAttributes<HTMLLabelElement>) {
  return (
    <label
      className={cn(
        "block text-xs font-medium tracking-tight text-[#9A9D9D]",
        className
      )}
      {...props}
    />
  );
}
