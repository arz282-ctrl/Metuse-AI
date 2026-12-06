"use client";

import { motion, useReducedMotion } from "motion/react";
import { DUR_WORD, EASE_OUT, STAGGER } from "./tokens";

type TextRevealProps = {
  text: string;
  className?: string;
  /** Seconds to wait before the first word starts. */
  delay?: number;
  /** Per-word stagger in seconds. */
  stagger?: number;
};

/**
 * Masked word-by-word headline entrance. Screen readers get the full text
 * once via aria-label; the animated words are presentational.
 */
export function TextReveal({ text, className, delay = 0, stagger = STAGGER }: TextRevealProps) {
  const reduceMotion = useReducedMotion();
  const words = text.split(" ");
  if (reduceMotion) {
    return <span className={className}>{text}</span>;
  }
  return (
    <span className={className} aria-label={text}>
      {words.map((word, index) => (
        <span
          key={`${word}-${index}`}
          aria-hidden
          className="-mb-[0.1em] inline-block overflow-hidden pb-[0.1em] align-bottom"
        >
          <motion.span
            className="inline-block will-change-transform"
            initial={{ y: "110%" }}
            whileInView={{ y: "0%" }}
            viewport={{ once: true, margin: "-40px" }}
            transition={{ duration: DUR_WORD, delay: delay + index * stagger, ease: EASE_OUT }}
          >
            {word}
          </motion.span>
          {index < words.length - 1 ? " " : null}
        </span>
      ))}
    </span>
  );
}
