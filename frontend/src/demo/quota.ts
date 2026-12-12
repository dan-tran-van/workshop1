import type { PlanId } from "../data/plans";
import type { DemoAccount } from "./accounts";

export type PlanLimits = {
  locations: number;
  /** null = unlimited */
  reviewsPerMonth: number | null;
  semanticSearch: boolean;
  marketComparison: boolean;
};

const paidDemoLimits: PlanLimits = { locations: 10, reviewsPerMonth: null, semanticSearch: true, marketComparison: true };

export const PLAN_LIMITS: Record<PlanId, PlanLimits> = {
  free: { locations: 1, reviewsPerMonth: 100, semanticSearch: false, marketComparison: false },
  pro: paidDemoLimits,
  business: paidDemoLimits,
};

export type QuotaKind = "locations" | "reviews" | "marketComparison";

/** Thrown by the demo API when an action would exceed the account's plan. */
export class QuotaExceededError extends Error {
  readonly kind: QuotaKind;
  constructor(kind: QuotaKind, message: string) {
    super(message);
    this.name = "QuotaExceededError";
    this.kind = kind;
  }
}

export type QuotaMeter = { used: number; limit: number | null };

export type QuotaStatus = {
  planId: PlanId;
  limits: PlanLimits;
  locations: QuotaMeter;
  reviews: QuotaMeter;
};

export function getQuotaStatus(account: DemoAccount, locationCount: number): QuotaStatus {
  const limits = PLAN_LIMITS[account.planId];
  return {
    planId: account.planId,
    limits,
    locations: { used: locationCount, limit: limits.locations },
    reviews: { used: account.usage.reviewsAnalyzed, limit: limits.reviewsPerMonth },
  };
}

export function assertCanAddLocation(account: DemoAccount, locationCount: number): void {
  const limit = PLAN_LIMITS[account.planId].locations;
  if (locationCount >= limit) {
    throw new QuotaExceededError(
      "locations",
      account.planId === "free"
        ? `The Free plan includes ${limit} location. Upgrade to Pro to add up to ${PLAN_LIMITS.pro.locations}.`
        : `Your plan includes up to ${limit} locations.`,
    );
  }
}

export function assertCanAnalyze(account: DemoAccount, reviewCount: number): void {
  const limit = PLAN_LIMITS[account.planId].reviewsPerMonth;
  if (limit === null) return;
  const used = account.usage.reviewsAnalyzed;
  if (used + reviewCount > limit) {
    throw new QuotaExceededError(
      "reviews",
      `This analysis needs ${reviewCount} reviews but only ${Math.max(0, limit - used)} of your ${limit} monthly reviews are left. Upgrade to Pro for unlimited analysis.`,
    );
  }
}

export function assertMarketComparison(account: DemoAccount): void {
  if (!PLAN_LIMITS[account.planId].marketComparison) {
    throw new QuotaExceededError("marketComparison", "Market comparison is a Pro feature. Upgrade to compare against competitors.");
  }
}
