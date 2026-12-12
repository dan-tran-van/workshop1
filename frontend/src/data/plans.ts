export type PlanId = "free" | "pro" | "business";
export type BillingCycle = "monthly" | "annual";

export type Plan = {
  id: PlanId;
  name: string;
  tagline: string;
  monthlyPrice: number;
  annualMonthlyPrice: number | null;
  trialDays: number;
  cta: string;
  highlighted: boolean;
  features: string[];
};

export const PLANS: (Plan & { annualMonthlyPrice: number })[] = [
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

export const BUSINESS_PLAN: Plan = {
  id: "business",
  name: "Business",
  tagline: "Unlimited analyses and more social visuals.",
  monthlyPrice: 149,
  annualMonthlyPrice: null,
  trialDays: 3,
  cta: "Start 3-day trial",
  highlighted: false,
  features: [],
};

export const SIGNUP_PLANS = [...PLANS, BUSINESS_PLAN];
export const BUSINESS_TIER = { id: "BUSINESS", name: BUSINESS_PLAN.name, monthlyPrice: BUSINESS_PLAN.monthlyPrice } as const;

export const PRICING_TIERS = [
  { id: "FREE", name: "Free", monthlyPrice: getPlan("free").monthlyPrice },
  { id: "PRO", name: "Pro", monthlyPrice: getPlan("pro").monthlyPrice },
  BUSINESS_TIER,
] as const;

type PricingTierId = (typeof PRICING_TIERS)[number]["id"];
type ComparisonValue = number | boolean | null;

export type CataloguePlan = {
  plan: PricingTierId;
  price_usd_per_month: number;
  competitor_limit: number | null;
  features: { feature: string; included: boolean }[];
  quotas: { metric: string; limit: number | null }[];
};

export type PlanCatalogueLoader = (signal: AbortSignal) => Promise<{ plans: CataloguePlan[] }>;

type ComparisonRow = {
  label: string;
  fallback: [ComparisonValue, ComparisonValue, ComparisonValue];
} & ({ metric: string } | { features: string[] } | { capacity: "competitors" });

// Keep the published tier table available in the standalone demo.
export const PLAN_COMPARISON: ComparisonRow[] = [
  { label: "Analyses / month", metric: "analyses", fallback: [5, 300, null] },
  { label: "Pinned or manual competitors", capacity: "competitors", fallback: [2, 15, null] },
  { label: "Competitive set + gap table", features: ["competitor_set", "competitor_gap"], fallback: [true, true, true] },
  { label: "Gap explanations / month", metric: "gap_explanations", fallback: [0, 100, null] },
  { label: "Manager chat / month", metric: "chat_messages", fallback: [0, 500, null] },
  { label: "Playbook refreshes / month", metric: "playbook_refreshes", fallback: [0, 30, null] },
  { label: "Price-Power Radar, Strike Alerts", features: ["price_power", "strike_alerts"], fallback: [false, true, true] },
  { label: "Text-to-speech", features: ["tts"], fallback: [false, true, true] },
  { label: "Social visuals / month", metric: "playbook_media", fallback: [0, 5, 3_000] },
];

const quotaFormatter = new Intl.NumberFormat("en-US");

export function comparisonLabel(row: ComparisonRow, tierIndex: number, plan?: CataloguePlan): string {
  let value = row.fallback[tierIndex];
  if (plan) {
    if ("metric" in row) {
      const quota = plan.quotas.find(({ metric }) => metric === row.metric);
      if (quota) value = quota.limit;
    } else if ("features" in row) {
      value = row.features.every((key) => plan.features.some(({ feature, included }) => feature === key && included));
    } else {
      value = plan.competitor_limit;
    }
  }

  if (value === null) return "Unlimited";
  if (value === false || value === 0) return "No";
  if (value === true) return "Yes";
  if ("metric" in row && row.metric === "playbook_media" && PRICING_TIERS[tierIndex].id === "BUSINESS") {
    return `${quotaFormatter.format(value)} (about ${quotaFormatter.format(Math.round(value / 30))} a day)`;
  }
  return quotaFormatter.format(value);
}

export function getPlan(id: PlanId): Plan {
  return SIGNUP_PLANS.find((plan) => plan.id === id) ?? PLANS[0];
}

export function planPrice(plan: Plan, billing: BillingCycle): number {
  return billing === "annual" ? plan.annualMonthlyPrice ?? plan.monthlyPrice : plan.monthlyPrice;
}

export function isPlanId(value: string | null | undefined): value is PlanId {
  return SIGNUP_PLANS.some((plan) => plan.id === value);
}
