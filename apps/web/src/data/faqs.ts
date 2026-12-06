export type Faq = {
  question: string;
  answer: string;
};

export const FAQS: Faq[] = [
  {
    question: "Which platforms can Metuse publish to?",
    answer:
      "Instagram and Facebook through the official Meta APIs — feed posts, Reels, and carousels — with insights synced back into your workspace.",
  },
  {
    question: "Do I stay in control of what ships?",
    answer:
      "Yes. Nothing publishes without a human approval, retries can never double-post, and ad campaigns are always created paused so spend never starts by accident.",
  },
  {
    question: "How does client work stay separate?",
    answer:
      "Each client gets an isolated workspace with its own connections, content calendar, approvals, and audit trail. Teammates only see the workspaces they belong to.",
  },
  {
    question: "What do I need to start?",
    answer:
      "Just an email address — signing up creates your first workspace immediately. Connect Meta and Google accounts later through a guided OAuth flow whenever you're ready to publish.",
  },
  {
    question: "Who is Metuse AI for?",
    answer:
      "Agencies running social for clients, and creators or operators who want research, production, publishing, and reporting in one system instead of five tools.",
  },
];
