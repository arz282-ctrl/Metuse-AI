import { Reveal } from "@/components/motion/Reveal";

const INTEGRATIONS = [
  "Meta Graph API",
  "Instagram Reels",
  "Meta Marketing API",
  "Google OAuth",
  "Vercel Workflows",
  "Ucuts + FFmpeg",
];

export function IntegrationStrip() {
  return (
    <section aria-label="Integrations" className="border-b border-[#2E3030] bg-[#121313]">
      <Reveal className="mx-auto flex max-w-6xl flex-col items-center gap-4 px-4 py-6 sm:flex-row sm:justify-between sm:px-6">
        <p className="text-xs font-medium uppercase tracking-[0.08em] text-[#9A9D9D]">
          Connected stack
        </p>
        <ul className="flex flex-wrap items-center justify-center gap-2">
          {INTEGRATIONS.map((name) => (
            <li
              key={name}
              className="rounded-full border border-[#2E3030] bg-[#1A1B1B] px-3.5 py-1.5 text-xs font-medium text-[#D4D6D6]"
            >
              {name}
            </li>
          ))}
        </ul>
      </Reveal>
    </section>
  );
}
