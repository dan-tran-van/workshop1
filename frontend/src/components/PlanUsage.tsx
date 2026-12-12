import { Check, Lock, Sparkles, X } from "lucide-react";
import { useRef } from "react";
import { BUSINESS_PLAN, getPlan, PLANS } from "../data/plans";
import type { DemoAccount } from "../demo/accounts";
import { getQuotaStatus, PLAN_LIMITS, type QuotaKind, type QuotaMeter } from "../demo/quota";

function formatDate(value: string): string {
  return new Date(value).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

function UsageMeter({ label, meter, unit }: { label: string; meter: QuotaMeter; unit: string }) {
  const unlimited = meter.limit === null;
  const ratio = unlimited ? 0 : Math.min(1, meter.used / Math.max(1, meter.limit ?? 1));
  const tone = unlimited ? "ok" : ratio >= 1 ? "full" : ratio >= 0.8 ? "warn" : "ok";
  return (
    <div className={`usage-meter usage-${tone}`} data-testid={`usage-${unit}`}>
      <div className="usage-meter-head">
        <span>{label}</span>
        <strong>{unlimited ? `${meter.used} used · Unlimited` : `${meter.used} / ${meter.limit}`}</strong>
      </div>
      <div
        className="usage-track"
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={meter.limit ?? undefined}
        aria-valuenow={meter.used}
      >
        <i style={{ width: unlimited ? "100%" : `${ratio * 100}%` }} />
      </div>
      {!unlimited && ratio >= 1 && <span className="usage-note">Limit reached for this plan.</span>}
    </div>
  );
}

export function PlanUsagePage({ account, locationCount, onUpgrade, onBusinessUpgrade }: {
  account: DemoAccount;
  locationCount: number;
  onUpgrade: () => void;
  onBusinessUpgrade: () => void;
}) {
  const businessDialog = useRef<HTMLDialogElement>(null);
  const quota = getQuotaStatus(account, locationCount);
  const plan = getPlan(account.planId);
  const returnPlan = getPlan(account.businessTrialReturnPlan?.planId ?? "free");
  const resetDate = new Date();
  resetDate.setMonth(resetDate.getMonth() + 1, 1);

  return (
    <div className="plan-usage-page">
      <section className="panel plan-summary-panel">
        <div>
          <span className="section-kicker">CURRENT PLAN</span>
          <h2 data-testid="current-plan">{plan.name}{account.trialEndsAt ? " trial" : ""}</h2>
          <p>
            {account.trialEndsAt
              ? `Trial ends ${formatDate(account.trialEndsAt)}. Demo mode: no payment is collected.`
              : "Free forever. Upgrade any time for more locations and unlimited analysis."}
            {account.planId === "business" && ` Your ${returnPlan.name} plan resumes afterward.`}
          </p>
        </div>
        {account.planId !== "business" && (
          <div className="plan-summary-actions">
            {account.planId === "free" && (
              <button type="button" className="button button-primary" onClick={onUpgrade}><Sparkles size={15} /> Upgrade to Pro</button>
            )}
            <button type="button" className={`button ${account.planId === "free" ? "button-secondary" : "button-primary"}`} onClick={() => businessDialog.current?.showModal()}>
              Upgrade to Business
            </button>
          </div>
        )}
      </section>

      <section className="panel">
        <div className="panel-heading"><div><h2>Usage this month</h2><p>Resets on {formatDate(resetDate.toISOString())}.</p></div></div>
        <div className="usage-grid">
          <UsageMeter label="Restaurant locations" meter={quota.locations} unit="locations" />
          <UsageMeter label="Reviews analyzed" meter={quota.reviews} unit="reviews" />
        </div>
      </section>

      <section className="panel">
        <div className="panel-heading"><div><h2>Features</h2><p>What your plan includes.</p></div></div>
        <ul className="plan-feature-list">
          <li><Check size={15} /> AI sentiment &amp; aspect insights</li>
          <li className={quota.limits.semanticSearch ? undefined : "locked"}>{quota.limits.semanticSearch ? <Check size={15} /> : <Lock size={14} />} Semantic review search {quota.limits.semanticSearch ? "" : "(keyword search only)"}</li>
          <li className={quota.limits.marketComparison ? undefined : "locked"}>{quota.limits.marketComparison ? <Check size={15} /> : <Lock size={14} />} Market comparison</li>
        </ul>
      </section>

      <dialog ref={businessDialog} className="add-dialog upgrade-dialog business-upgrade-dialog" aria-labelledby="business-upgrade-title" aria-describedby="business-upgrade-terms">
        <div className="dialog-heading">
          <div>
            <h2 id="business-upgrade-title">Upgrade to Business</h2>
            <p id="business-upgrade-terms">Try Business for {BUSINESS_PLAN.trialDays} days. No payment is collected. Your {plan.name} plan resumes after the trial.</p>
          </div>
        </div>
        <div className="dialog-actions">
          <button type="button" className="button button-secondary" onClick={() => businessDialog.current?.close()}>Cancel</button>
          <button type="button" className="button button-primary" onClick={() => {
            businessDialog.current?.close();
            onBusinessUpgrade();
          }}>{BUSINESS_PLAN.cta}</button>
        </div>
      </dialog>
    </div>
  );
}

const UPGRADE_COPY: Record<QuotaKind, string> = {
  locations: "You've reached the location limit on the Free plan.",
  reviews: "You've used up this month's review analysis on the Free plan.",
  marketComparison: "Market comparison is included with Pro.",
};

export function UpgradeDialog({ kind, message, onUpgrade, onClose }: {
  kind: QuotaKind;
  message?: string;
  onUpgrade: () => void;
  onClose: () => void;
}) {
  const pro = PLANS.find((plan) => plan.id === "pro")!;
  return (
    <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <section className="add-dialog upgrade-dialog" role="dialog" aria-modal="true" aria-labelledby="upgrade-title">
        <div className="dialog-heading">
          <div>
            <span className="section-kicker">PLAN LIMIT</span>
            <h2 id="upgrade-title">Upgrade to Pro</h2>
            <p>{UPGRADE_COPY[kind]}</p>
          </div>
          <button type="button" className="quiet-icon-button" aria-label="Close dialog" onClick={onClose}><X size={15} /></button>
        </div>
        {message && <p className="upgrade-detail">{message}</p>}
        <ul className="plan-feature-list">
          <li><Check size={15} /> Up to {PLAN_LIMITS.pro.locations} locations</li>
          <li><Check size={15} /> Unlimited review analysis</li>
          <li><Check size={15} /> Semantic search &amp; market comparison</li>
        </ul>
        <p className="upgrade-detail">{pro.trialDays}-day free trial, then ${pro.monthlyPrice}/mo. Demo mode: no card is charged.</p>
        <div className="dialog-actions">
          <button type="button" className="button button-secondary" onClick={onClose}>Not now</button>
          <button type="button" className="button button-primary" onClick={onUpgrade}><Sparkles size={15} /> Start Pro trial</button>
        </div>
      </section>
    </div>
  );
}

export function LockedFeature({ title, body, onUpgrade }: { title: string; body: string; onUpgrade: () => void }) {
  return (
    <section className="panel locked-feature" aria-label={`${title} locked`}>
      <span className="locked-icon"><Lock size={20} /></span>
      <h2>{title} is a Pro feature</h2>
      <p>{body}</p>
      <button type="button" className="button button-primary" onClick={onUpgrade}><Sparkles size={15} /> Upgrade to Pro</button>
    </section>
  );
}
