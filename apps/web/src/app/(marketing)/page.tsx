import { Faq } from "@/components/marketing/faq";
import { FeaturesList } from "@/components/marketing/features-list";
import { FinalCta } from "@/components/marketing/final-cta";
import { Hero } from "@/components/marketing/hero";
import { HowItWorks } from "@/components/marketing/how-it-works";
import { IntegrationStrip } from "@/components/marketing/integration-strip";
import { Problem } from "@/components/marketing/problem";
import { Testimonials } from "@/components/marketing/testimonials";

export default function LandingPage() {
  return (
    <>
      <Hero />
      <IntegrationStrip />
      <Problem />
      <FeaturesList />
      <HowItWorks />
      <Testimonials />
      <Faq />
      <FinalCta />
    </>
  );
}
