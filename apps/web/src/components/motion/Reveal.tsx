"use client";

import { motion, useReducedMotion } from "motion/react";
import type { ReactNode } from "react";
import { DUR_BASE, EASE_OUT } from "./tokens";

type RevealProps = {
  children: ReactNode;
  className?: string;
  /** Seconds to wait before starting. */
  delay?: number;
  /** Vertical travel distance in px (transform-only, no layout shift). */
  y?: number;
  /** Re-run every time it enters view when false. */
  once?: boolean;
};

export function Reveal({ children, className, delay = 0, y = 24, once = true }: RevealProps) {
  const reduceMotion = useReducedMotion();
  if (reduceMotion) {
    return <div className={className}>{children}</div>;
  }
  return (
    <motion.div
      className={className}
      initial={{ opacity: 0, y }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once, margin: "-80px" }}
      transition={{ duration: DUR_BASE, delay, ease: EASE_OUT }}
    >
      {children}
    </motion.div>
  );
}
