import { Reveal } from "@/components/motion/Reveal";

const INTEGRATIONS = ["Instagram", "Facebook", "Google", "Ucuts", "FFmpeg"];

export function IntegrationStrip() {
  return (
    <section aria-label="Integrations" className="border-y border-border bg-card">
      <Reveal className="mx-auto flex max-w-6xl flex-col items-center gap-4 px-4 py-8 sm:flex-row sm:justify-between sm:px-6">
        <p className="text-sm font-semibold text-muted-foreground">
          Plugs into the platforms you already run on
        </p>
        <ul className="flex flex-wrap items-center justify-center gap-2.5">
          {INTEGRATIONS.map((name) => (
            <li
              key={name}
              className="rounded-lg border border-border bg-background px-4 py-2 text-sm font-bold"
            >
              {name}
            </li>
          ))}
        </ul>
      </Reveal>
    </section>
  );
}
