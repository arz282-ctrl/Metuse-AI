# Security Policy

## Supported versions

Security fixes ship on `main`. Use the latest commit.

## Report a vulnerability

Use GitHub private vulnerability reporting on this repository.
Do not open a public issue for a suspected vulnerability.

Include: affected endpoint or file, reproduction steps, and impact.
Expect an initial response within 72 hours.

## Secrets handling

Never commit `.env`, service-role keys, JWT secrets, or OAuth secrets.
Copy `.env.example` locally and inject production secrets via the host
(Render environment, Supabase dashboard, Cloudflare Pages).

The web client must never receive `SUPABASE_SERVICE_ROLE_KEY`,
`SUPABASE_JWT_SECRET`, or any `*_SECRET` value. Browser-safe values are
only the `NEXT_PUBLIC_*` keys, and RLS still enforces tenancy.
