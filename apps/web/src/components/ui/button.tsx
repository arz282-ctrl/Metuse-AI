import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex cursor-pointer items-center justify-center gap-2 whitespace-nowrap rounded-lg text-sm font-medium transition-[transform,background-color,border-color,color,opacity] duration-150 ease-[cubic-bezier(0.23,1,0.32,1)] active:scale-[0.97] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60 focus-visible:ring-offset-2 focus-visible:ring-offset-background disabled:pointer-events-none disabled:opacity-45",
  {
    variants: {
      variant: {
        default:
          "bg-[#F5F5F5] text-[#0B0C0C] hover:bg-white",
        pill:
          "rounded-full bg-[#F5F5F5] text-[#0B0C0C] hover:bg-white",
        secondary:
          "border border-[#2E3030] bg-[#242525] text-[#F5F5F5] hover:border-[#343636] hover:bg-[#2E3030]",
        outline:
          "border border-[#343636] bg-transparent text-[#F5F5F5] hover:border-[#464949] hover:bg-[#242525]",
        ghost:
          "bg-transparent text-[#9A9D9D] hover:bg-[#242525] hover:text-[#F5F5F5]",
        destructive:
          "bg-[#E5484D] text-white hover:bg-[#E5484D]/90",
      },
      size: {
        default: "h-9 px-4 py-2",
        sm: "h-8 px-3 text-xs",
        lg: "h-10 px-5 text-sm",
        icon: "h-9 w-9",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  }
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, ...props }, ref) => (
    <button ref={ref} className={cn(buttonVariants({ variant, size, className }))} {...props} />
  )
);
Button.displayName = "Button";
