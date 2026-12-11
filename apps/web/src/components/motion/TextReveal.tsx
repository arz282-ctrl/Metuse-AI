"use client";

import { motion, useReducedMotion } from "motion/react";
import { DUR_WORD, EASE_OUT, STAGGER } from "./tokens";

type TextRevealProps = {
  text: string;
  className?: string;
  /** Semantic heading element (defaults to h1). */
  as?: "h1" | "h2";
  /** Seconds to wait before the first word starts. */
  delay?: number;
  /** Per-word stagger in seconds. */
  stagger?: number;
};

/**
 * Masked word-by-word headline entrance animated immediately on mount.
 * Screen readers get the full semantic heading text via aria-label while
 * individual word spans remain presentational.
 */
export function TextReveal({
  text,
  className,
  as: Tag = "h1",
  delay = 0,
  stagger = STAGGER,
}: TextRevealProps) {
  const reduceMotion = useReducedMotion();
  const words = text.split(" ");
  if (reduceMotion) {
    return <Tag className={className}>{text}</Tag>;
  }
  return (
    <Tag className={className} aria-label={text}>
      {words.map((word, index) => (
        <span
          key={`${word}-${index}`}
          aria-hidden
          className="-mb-[0.12em] inline-block overflow-hidden pb-[0.12em] align-bottom"
        >
          <motion.span
            className="inline-block will-change-transform"
            initial={{ opacity: 0, transform: "translateY(65%)" }}
            animate={{ opacity: 1, transform: "translateY(0%)" }}
            transition={{ duration: DUR_WORD, delay: delay + index * stagger, ease: EASE_OUT }}
          >
            {word}
          </motion.span>
          {index < words.length - 1 ? "\u00A0" : null}
        </span>
      ))}
    </Tag>
  );
}
