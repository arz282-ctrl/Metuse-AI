# Metuse AI — Design System Master File (Ash & Dim White)

> **SOURCE OF TRUTH:** Aligned 1:1 with the official Metuse Brand Guidelines & Dark Mode Design System ("Ash & Dim White"). When building any page, check `design-system/pages/[page-name].md` for page-specific overrides first; otherwise follow these rules strictly.

---

## 1. Brand Direction

- **Essence:** Connected. Minimal. Premium.
- **Language:** Deep obsidian/charcoal surfaces (`#0B0C0C`, `#1A1B1B`, `#242525`) paired with soft dim-white typography and primary actions (`#F5F5F5`), hairline borders (`#2E3030`), and zero decorative color clutter.

## 2. Color Tokens

| Role | Name | Hex | CSS Variable |
|------|------|-----|--------------|
| Canvas Background | Obsidian | `#0B0C0C` | `--background` |
| Surface / Card | Surface | `#1A1B1B` | `--card` |
| Elevated Control / Pill | Ash (Primary) | `#242525` | `--secondary` |
| Hover / Active Border | Ash Light | `#343636` | `--ash-light` |
| Subtle Track / Muted Control | Ash Muted | `#464949` | `--ash-muted` |
| Hairline Divider | Border | `#2E3030` | `--border` |
| Primary Ink & CTA Fill | Dim White | `#F5F5F5` | `--foreground` / `--primary` |
| Secondary Copy | Text Muted | `#9A9D9D` | `--muted-foreground` |
| Error / Delete | Destructive | `#E5484D` | `--destructive` |

## 3. Typography

- **Primary Font:** `Inter`, system sans-serif fallback
- **Monospace Font:** `JetBrains Mono`, ui-monospace (for sequence IDs, SHA-256 digests, and audit actions)
- **Heading:** `600–700`, letter-spacing `-0.04em`
- **Subtitle:** `500`, letter-spacing `-0.02em`
- **Body:** `400`, letter-spacing `0`
- **Metrics / Counters:** `font-variant-numeric: tabular-nums`

## 4. Corner Radius

- **None:** `0px`
- **Small:** `8px` (`rounded-lg`) — inputs, selects, standard buttons
- **Medium:** `12px` (`rounded-xl`) — cards, panels, modals
- **Full:** `999px` (`rounded-full`) — pill CTAs, badges, avatars

## 5. Interaction & Motion Craft

- **Easing:** `--ease-out: cubic-bezier(0.23, 1, 0.32, 1)`
- **Press Feedback:** `active:scale-[0.97]` (`150ms`) on interactive buttons
- **No `transition-all`:** Transition explicit properties (`transform`, `background-color`, `border-color`, `color`, `opacity`) under `200ms`
- **Accessibility:** Minimum 4.5:1 contrast, visible keyboard focus rings, `@media (prefers-reduced-motion: reduce)` honored, SVG icons only (never emojis)
