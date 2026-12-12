export type PlanId = "free" | "pro";
export type BillingCycle = "monthly" | "annual";

export type Plan = {
  id: PlanId;
  name: string;
  tagline: string;
  monthlyPrice: number;
  annualMonthlyPrice: number;
  trialDays: number;
  cta: string;
  highlighted: boolean;
  features: string[];
};

export const PLANS: Plan[] = [
  {
    id: "free",
    name: "Free",
    tagline: "For a single location getting started with guest feedback.",
    monthlyPrice: 0,
    annualMonthlyPrice: 0,
    trialDays: 0,
    cta: "Start free",
    highlighted: false,
    features: [
      "1 restaurant location",
      "100 reviews analyzed per month",
      "AI sentiment & aspect insights",
      "Keyword review search",
      "Weekly Google review sync",
    ],
  },
  {
    id: "pro",
    name: "Pro",
    tagline: "For growing groups that want to outcompete their market.",
    monthlyPrice: 49,
    annualMonthlyPrice: 39,
    trialDays: 14,
    cta: "Start 14-day Pro trial",
    highlighted: true,
    features: [
      "Up to 10 restaurant locations",
      "Unlimited review analysis",
      "Semantic review search",
      "Market comparison & competitor set",
      "Gap-to-Win playbook",
      "Menu Price-Power Radar",
      "Daily sync & bad-review alerts",
    ],
  },
];

export type ComparisonRow = { label: string; free: string | boolean; pro: string | boolean };

export const PLAN_COMPARISON: ComparisonRow[] = [
  { label: "Locations", free: "1", pro: "Up to 10" },
  { label: "Reviews analyzed / month", free: "100", pro: "Unlimited" },
  { label: "AI sentiment & aspects", free: true, pro: true },
  { label: "Review search", free: "Keyword", pro: "Semantic" },
  { label: "Market comparison & competitor set", free: false, pro: true },
  { label: "Gap-to-Win playbook", free: false, pro: true },
  { label: "Menu Price-Power Radar", free: false, pro: true },
  { label: "Google review sync", free: "Weekly", pro: "Daily" },
  { label: "Bad-review & strike alerts", free: false, pro: true },
];

export function getPlan(id: PlanId): Plan {
  return PLANS.find((plan) => plan.id === id) ?? PLANS[0];
}

export function planPrice(plan: Plan, billing: BillingCycle): number {
  return billing === "annual" ? plan.annualMonthlyPrice : plan.monthlyPrice;
}

export function isPlanId(value: string | null | undefined): value is PlanId {
  return value === "free" || value === "pro";
}
