import Link from "next/link";
import { MetuseLogo } from "@/components/ui/metuse-logo";

const PRODUCT_LINKS = [
  { href: "/features", label: "Platform" },
  { href: "/#how-it-works", label: "Workflow" },
  { href: "/#faq", label: "FAQ" },
];

const ACCOUNT_LINKS = [
  { href: "/login", label: "Sign in" },
  { href: "/register", label: "Get Started" },
  { href: "/dashboard", label: "Dashboard" },
];

export function MarketingFooter() {
  return (
    <footer className="border-t border-[#2E3030] bg-[#121313]">
      <div className="mx-auto grid max-w-6xl gap-10 px-4 py-12 sm:px-6 md:grid-cols-[1.5fr_1fr_1fr]">
        <div>
          <MetuseLogo />
          <p className="mt-3 max-w-xs text-sm leading-relaxed text-[#9A9D9D]">
            Connected. Minimal. Accountable. Multi-tenant AI operations for agencies and creators.
          </p>
        </div>
        <nav aria-label="Product">
          <p className="text-[11px] font-medium uppercase tracking-[0.08em] text-[#6C7070]">
            Platform
          </p>
          <ul className="mt-3 space-y-2">
            {PRODUCT_LINKS.map((link) => (
              <li key={link.href}>
                <Link
                  href={link.href}
                  className="text-sm text-[#9A9D9D] transition-colors hover:text-[#F5F5F5]"
                >
                  {link.label}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
        <nav aria-label="Account">
          <p className="text-[11px] font-medium uppercase tracking-[0.08em] text-[#6C7070]">
            Workspace
          </p>
          <ul className="mt-3 space-y-2">
            {ACCOUNT_LINKS.map((link) => (
              <li key={link.href}>
                <Link
                  href={link.href}
                  className="text-sm text-[#9A9D9D] transition-colors hover:text-[#F5F5F5]"
                >
                  {link.label}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      </div>
      <div className="border-t border-[#2E3030]">
        <div className="mx-auto flex max-w-6xl flex-col gap-1 px-4 py-5 text-xs text-[#6C7070] sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <p>© 2026 Metuse AI. Apache-2.0 Open Source.</p>
          <p>One platform. Endless possibilities.</p>
        </div>
      </div>
    </footer>
  );
}
