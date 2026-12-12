import type { BillingCycle, PlanId } from "../data/plans";
import { getPlan } from "../data/plans";
import { useEffect, useState } from "react";

/**
 * Browser-only demo accounts created by the mocked signup flow.
 * Nothing here talks to the backend; passwords are stored only as a SHA-256 hash.
 */

const ACCOUNTS_KEY = "gather-demo-accounts";
const SESSION_KEY = "gather-demo-session";

export type DemoUsage = {
  /** Billing period as YYYY-MM; usage resets when the month changes. */
  period: string;
  reviewsAnalyzed: number;
};

type BusinessTrialReturnPlan = {
  planId: Exclude<PlanId, "business">;
  billing: BillingCycle;
  trialEndsAt: string | null;
};

export type DemoAccount = {
  id: number;
  fullName: string;
  email: string;
  passwordHash: string;
  restaurantName: string;
  planId: PlanId;
  billing: BillingCycle;
  createdAt: string;
  trialEndsAt: string | null;
  businessTrialReturnPlan?: BusinessTrialReturnPlan;
  usage: DemoUsage;
};

export function currentPeriod(date = new Date()): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}`;
}

function readAccounts(): DemoAccount[] {
  try {
    const raw = window.localStorage.getItem(ACCOUNTS_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? (parsed as DemoAccount[]) : [];
  } catch {
    return [];
  }
}

function writeAccounts(accounts: DemoAccount[]): void {
  try {
    window.localStorage.setItem(ACCOUNTS_KEY, JSON.stringify(accounts));
  } catch {
    // Storage unavailable: the demo still works for this page view.
  }
}

function normalizeEmail(email: string): string {
  return email.trim().toLowerCase();
}

export async function hashPassword(password: string): Promise<string> {
  const bytes = new TextEncoder().encode(`gather-demo:${password}`);
  if (window.crypto?.subtle) {
    const digest = await window.crypto.subtle.digest("SHA-256", bytes);
    return Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, "0")).join("");
  }
  // Non-secure contexts have no SubtleCrypto; fall back to a simple non-reversible-ish digest.
  let hash = 0;
  for (const byte of bytes) hash = (hash * 31 + byte) >>> 0;
  return `fallback-${hash.toString(16)}`;
}

export function findDemoAccountByEmail(email: string): DemoAccount | null {
  const target = normalizeEmail(email);
  return readAccounts().find((account) => account.email === target) ?? null;
}

export function getDemoAccount(id: number): DemoAccount | null {
  const account = readAccounts().find((item) => item.id === id) ?? null;
  if (!account) return null;

  const now = new Date();
  const period = currentPeriod(now);
  const expired = account.planId === "business" && account.trialEndsAt !== null && Date.parse(account.trialEndsAt) <= now.getTime();
  if (!expired && account.usage.period === period) return account;

  return saveDemoAccount({
    ...account,
    ...(expired ? {
      ...(account.businessTrialReturnPlan ?? { planId: "free", billing: "monthly", trialEndsAt: null }),
      businessTrialReturnPlan: undefined,
    } : {}),
    usage: account.usage.period === period ? account.usage : { period, reviewsAnalyzed: 0 },
  });
}

export function saveDemoAccount(account: DemoAccount): DemoAccount {
  const accounts = readAccounts();
  const index = accounts.findIndex((item) => item.id === account.id);
  if (index >= 0) accounts[index] = account;
  else accounts.push(account);
  writeAccounts(accounts);
  window.dispatchEvent(new CustomEvent(ACCOUNT_EVENT, { detail: account.id }));
  return account;
}

/** Fired on window whenever a demo account changes (usage, plan). */
export const ACCOUNT_EVENT = "gather-demo-account-updated";

export type NewDemoAccount = {
  fullName: string;
  email: string;
  password: string;
  restaurantName: string;
  planId: PlanId;
  billing: BillingCycle;
};

export async function createDemoAccount(input: NewDemoAccount): Promise<DemoAccount> {
  if (findDemoAccountByEmail(input.email)) throw new Error("An account with this email already exists.");
  const now = new Date();
  const plan = getPlan(input.planId);
  const account: DemoAccount = {
    // Large ids keep demo users clearly apart from backend user ids.
    id: 900_000 + readAccounts().length + 1,
    fullName: input.fullName.trim(),
    email: normalizeEmail(input.email),
    passwordHash: await hashPassword(input.password),
    restaurantName: input.restaurantName.trim(),
    planId: input.planId,
    billing: plan.annualMonthlyPrice === null ? "monthly" : input.billing,
    createdAt: now.toISOString(),
    trialEndsAt: plan.trialDays > 0 ? new Date(now.getTime() + plan.trialDays * 86_400_000).toISOString() : null,
    usage: { period: currentPeriod(now), reviewsAnalyzed: 0 },
  };
  return saveDemoAccount(account);
}

/** Returns the account when email + password match a demo account, otherwise null. */
export async function authenticateDemoAccount(email: string, password: string): Promise<DemoAccount | null> {
  const account = findDemoAccountByEmail(email);
  if (!account) return null;
  if (account.passwordHash !== (await hashPassword(password))) throw new Error("Invalid email or password.");
  return getDemoAccount(account.id);
}

export function upgradeDemoAccount(id: number, target: "pro" | "business" = "pro"): DemoAccount | null {
  const account = getDemoAccount(id);
  if (!account || account.planId === target || account.planId === "business") return account;
  const plan = getPlan(target);
  return saveDemoAccount({
    ...account,
    planId: target,
    trialEndsAt: new Date(Date.now() + plan.trialDays * 86_400_000).toISOString(),
    ...(target === "business" ? {
      billing: "monthly",
      businessTrialReturnPlan: { planId: account.planId, billing: account.billing, trialEndsAt: account.trialEndsAt },
    } : {}),
  });
}

export function recordReviewsAnalyzed(id: number, count: number): DemoAccount | null {
  const account = getDemoAccount(id);
  if (!account) return null;
  return saveDemoAccount({ ...account, usage: { ...account.usage, reviewsAnalyzed: account.usage.reviewsAnalyzed + count } });
}

export function startDemoSession(id: number): void {
  window.sessionStorage.setItem(SESSION_KEY, String(id));
}

export function getDemoSessionId(): number | null {
  const raw = window.sessionStorage.getItem(SESSION_KEY);
  const id = raw ? Number(raw) : NaN;
  return Number.isFinite(id) ? id : null;
}

export function endDemoSession(): void {
  window.sessionStorage.removeItem(SESSION_KEY);
}

/** Simulates network latency for mocked flows. */
export function simulateLatency(ms = 800): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

/** Live view of a demo account; re-renders when usage or plan changes. */
export function useDemoAccount(id: number | null): DemoAccount | null {
  const [account, setAccount] = useState<DemoAccount | null>(() => (id === null ? null : getDemoAccount(id)));
  useEffect(() => {
    if (id === null) {
      setAccount(null);
      return;
    }
    setAccount(getDemoAccount(id));
    const onChange = (event: Event) => {
      if ((event as CustomEvent<number>).detail === id) setAccount(readAccounts().find((item) => item.id === id) ?? null);
    };
    window.addEventListener(ACCOUNT_EVENT, onChange);
    return () => window.removeEventListener(ACCOUNT_EVENT, onChange);
  }, [id]);

  useEffect(() => {
    if (account?.id !== id || account.planId !== "business" || !account.trialEndsAt) return;
    const timeout = window.setTimeout(() => setAccount(getDemoAccount(account.id)), Math.max(0, Date.parse(account.trialEndsAt) - Date.now()));
    return () => window.clearTimeout(timeout);
  }, [account, id]);
  return account;
}
