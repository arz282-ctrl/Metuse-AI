import {
  BarChart3,
  Clapperboard,
  Search,
  Send,
  type LucideIcon,
} from "lucide-react";

export type Feature = {
  index: string;
  title: string;
  blurb: string;
  points: string[];
  icon: LucideIcon;
};

/** Single source of truth for the landing features list and /features. */
export const FEATURES: Feature[] = [
  {
    index: "01",
    title: "Research agents",
    blurb: "Trend scans and SEO briefs land in your workspace every morning.",
    points: ["Daily trend research per client", "SEO and AEO briefs matched to demand"],
    icon: Search,
  },
  {
    index: "02",
    title: "Video + editing",
    blurb: "Generate clips, cut them in the cloud, and version every edit.",
    points: ["Multi-provider video generation", "Cloud timeline editing with QA checks"],
    icon: Clapperboard,
  },
  {
    index: "03",
    title: "Publishing + approvals",
    blurb: "Schedule everywhere, approve anything, never double-post.",
    points: [
      "Approval-gated Instagram and Facebook publishing",
      "Duplicate prevention with version-bound sign-off",
    ],
    icon: Send,
  },
  {
    index: "04",
    title: "Ads + analytics",
    blurb: "Read, draft, and launch Meta campaigns that start paused.",
    points: ["Ad discovery with prompt-built drafts", "Spend tracking plus Conversions API"],
    icon: BarChart3,
  },
];
