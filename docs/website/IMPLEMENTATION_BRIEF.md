# Metuse AI Website — Implementation Brief

**Status:** brief locked by owner. Architecture planning starts on owner's word.
**Design authority:** `ui-ux-pro-max` skill (installed from `Desktop/ui-ux-pro-max-skill`,
verified identical + CLI smoke-tested). Its workflow governs all visual work below.

## Objective

A high-converting Next.js marketing website for Metuse AI: motion-driven
storytelling (frame sequences, text reveals), full features presentation, and
working sign in / sign up.

## Starting point (verified in repo)

- `apps/web`: Next.js 15.3 + React 19 + Tailwind v4 + lucide-react. **No motion
  library installed yet** — one will be added at build time.
- Current `/` is a Phase-1 placeholder (infra-focused copy, "Phase 1
  Foundation" badge) that redirects signed-in users to `/dashboard`.
- Auth already works: `/login`, `/register`, `useAuth()` context, shadcn-style
  `@/components/ui/*`, backed by FastAPI (email/password + Meta/Google OAuth).
- Product app routes (`(app)/*`: dashboard, studio, publishing, ads, …) already
  exist — the website must route into them, not duplicate them.

## How the skill will drive the build

1. `search.py "<query>" --design-system` for the locked style direction, then
   `--persist` to `design-system/MASTER.md` (+ per-page overrides) as the source
   of truth across sessions.
2. `--domain landing` for hero / social-proof / pricing / FAQ structure and CTA
   strategy; `--domain ux` as the pre-delivery validation pass.
3. Hard constraints from the skill: a11y first (4.5:1, focus rings, keyboard),
   `prefers-reduced-motion` respected, transform/opacity-only animation,
   one primary CTA per screen, SVG icons only.

## Proposed scope (pending owner call)

- Marketing surface: hero (text reveals + product frame), social proof,
  features (bento), how-it-works, product visuals, testimonials, pricing
  teaser, FAQ, final CTA + footer.
- Auth: keep `/login` + `/register`, restyle to the new system, keep
  Meta/Google buttons wired to the existing backend flow.
- Motion: scroll-triggered reveals, staggered text/frame entrances, page
  transitions — all interruptible and reduced-motion safe.

## Locked decisions (owner, 2026-11-29)

1. Placement: **extend `apps/web`** — replace placeholder `/`, keep `/login`,
   `/register`, and `(app)/*` routes.
2. Style direction: **light clean** — bright, airy SaaS look.
3. Conversion goal: **free signup** — hero CTA drives to `/register`.
