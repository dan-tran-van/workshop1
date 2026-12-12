import { useState } from "react";
import { ArrowLeft, Check, CircleCheck, Info, LoaderCircle, ShieldCheck, Waves } from "lucide-react";
import { BUSINESS_TIER, SIGNUP_PLANS, getPlan, isPlanId, planPrice, type BillingCycle, type Plan, type PlanCatalogueLoader, type PlanId } from "../../data/plans";
import { createDemoAccount, findDemoAccountByEmail, simulateLatency, type DemoAccount } from "../../demo/accounts";
import { navigate } from "../../utils/publicRoute";
import { usePlanCatalogue } from "./usePlanCatalogue";

type Step = "account" | "plan" | "payment" | "success";

type AccountForm = {
  fullName: string;
  email: string;
  restaurantName: string;
  password: string;
};

type AccountErrors = Partial<Record<keyof AccountForm, string>>;

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function validateAccount(form: AccountForm): AccountErrors {
  const errors: AccountErrors = {};
  if (!form.fullName.trim()) errors.fullName = "Enter your full name.";
  if (!EMAIL_PATTERN.test(form.email.trim())) errors.email = "Enter a valid work email.";
  if (!form.restaurantName.trim()) errors.restaurantName = "Enter your restaurant name.";
  if (form.password.length < 8) errors.password = "Password must be at least 8 characters.";
  return errors;
}

function formatDate(value: string): string {
  return new Date(value).toLocaleDateString(undefined, { month: "long", day: "numeric", year: "numeric" });
}

export function SignupFlow({ params, loadPlans }: { params: URLSearchParams; loadPlans: PlanCatalogueLoader }) {
  const initialPlan = params.get("plan");
  const initialBilling = params.get("billing");
  const [step, setStep] = useState<Step>("account");
  const [planId, setPlanId] = useState<PlanId>(isPlanId(initialPlan) ? initialPlan : "free");
  const [billing, setBilling] = useState<BillingCycle>(initialBilling === "annual" ? "annual" : "monthly");
  const [form, setForm] = useState<AccountForm>({ fullName: "", email: "", restaurantName: "", password: "" });
  const [errors, setErrors] = useState<AccountErrors>({});
  const [submitting, setSubmitting] = useState(false);
  const [subscription, setSubscription] = useState<DemoAccount | null>(null);
  const [submitError, setSubmitError] = useState("");

  const catalogue = usePlanCatalogue(loadPlans);
  const plan = getPlan(planId);
  const businessTrial = planId === "business";
  const hasTrial = plan.trialDays > 0;
  const effectiveBilling = businessTrial ? "monthly" : billing;
  const price = signupPrice(plan);
  const steps: Step[] = hasTrial ? ["account", "plan", "payment"] : ["account", "plan"];
  const stepLabels: Record<Step, string> = { account: "Account", plan: "Plan", payment: "Payment", success: "Done" };

  function signupPrice(option: Plan) {
    if (option.id === "business") {
      return catalogue.find(({ plan }) => plan === BUSINESS_TIER.id)?.price_usd_per_month ?? option.monthlyPrice;
    }
    return planPrice(option, billing);
  }

  function update(field: keyof AccountForm, value: string) {
    setForm((current) => ({ ...current, [field]: value }));
    if (errors[field]) setErrors((current) => ({ ...current, [field]: undefined }));
  }

  function submitAccount(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const nextErrors = validateAccount(form);
    if (!nextErrors.email && findDemoAccountByEmail(form.email)) nextErrors.email = "An account with this email already exists. Sign in instead.";
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length === 0) setStep("plan");
  }

  async function complete() {
    setSubmitting(true);
    setSubmitError("");
    try {
      await simulateLatency();
      const account = await createDemoAccount({ ...form, planId, billing: effectiveBilling });
      setSubscription(account);
      setStep("success");
    } catch (error) {
      setSubmitError(error instanceof Error ? error.message : "Unable to create your account.");
    } finally {
      setSubmitting(false);
    }
  }

  function continueFromPlan() {
    if (hasTrial) setStep("payment");
    else void complete();
  }

  return (
    <main className="auth-page mk-signup-page">
      <section className="auth-card mk-signup-card">
        <a className="brand auth-brand" href="#/" aria-label="gather home">
          <span className="brand-mark"><Waves size={21} strokeWidth={2.5} /></span>
          <span className="brand-name">gather<span>.</span></span>
        </a>

        {step !== "success" && (
          <ol className="mk-stepper" aria-label="Signup progress">
            {steps.map((item, index) => {
              const currentIndex = steps.indexOf(step);
              const state = index < currentIndex ? "done" : index === currentIndex ? "current" : "todo";
              return (
                <li key={item} className={state} aria-current={state === "current" ? "step" : undefined}>
                  <span>{state === "done" ? <Check size={12} /> : index + 1}</span>{stepLabels[item]}
                </li>
              );
            })}
          </ol>
        )}

        {step === "account" && (
          <>
            <span className="section-kicker">CREATE ACCOUNT</span>
            <h1>Start with gather</h1>
            <p>Tell us about you and your restaurant.</p>
            <div className="mk-demo-notice" role="note">
              <Info size={16} aria-hidden="true" />
              <span><b>Demo mode:</b> Your account is stored in this browser. No payment is collected.</span>
            </div>
            <form onSubmit={submitAccount} noValidate>
              <label>Full name<input autoComplete="name" value={form.fullName} onChange={(e) => update("fullName", e.target.value)} aria-invalid={Boolean(errors.fullName)} />{errors.fullName && <span className="mk-field-error">{errors.fullName}</span>}</label>
              <label>Work email<input type="email" autoComplete="email" value={form.email} onChange={(e) => update("email", e.target.value)} aria-invalid={Boolean(errors.email)} />{errors.email && <span className="mk-field-error">{errors.email}</span>}</label>
              <label>Restaurant name<input autoComplete="organization" value={form.restaurantName} onChange={(e) => update("restaurantName", e.target.value)} aria-invalid={Boolean(errors.restaurantName)} />{errors.restaurantName && <span className="mk-field-error">{errors.restaurantName}</span>}</label>
              <label>Password<input type="password" autoComplete="new-password" value={form.password} onChange={(e) => update("password", e.target.value)} aria-invalid={Boolean(errors.password)} />{errors.password && <span className="mk-field-error">{errors.password}</span>}</label>
              <button type="submit" className="button button-primary auth-submit">Continue</button>
            </form>
            <p className="mk-auth-switch">Already have an account? <a href="#/login">Sign in</a></p>
          </>
        )}

        {step === "plan" && (
          <>
            <span className="section-kicker">CHOOSE A PLAN</span>
            <h1>Pick your plan</h1>
            <p>You can change plans at any time.</p>
            {!businessTrial && <div className="mk-billing-toggle mk-billing-toggle-sm" role="group" aria-label="Billing cycle">
              <button type="button" aria-pressed={billing === "monthly"} className={billing === "monthly" ? "active" : undefined} onClick={() => setBilling("monthly")}>Monthly</button>
              <button type="button" aria-pressed={billing === "annual"} className={billing === "annual" ? "active" : undefined} onClick={() => setBilling("annual")}>Annual <span className="mk-save">-20%</span></button>
            </div>}
            <div className="mk-plan-options" role="radiogroup" aria-label="Plan">
              {SIGNUP_PLANS.map((option) => (
                <label key={option.id} className={`mk-plan-option${option.id === planId ? " selected" : ""}`}>
                  <input type="radio" name="plan" value={option.id} checked={option.id === planId} onChange={() => setPlanId(option.id)} />
                  <span className="mk-plan-option-body">
                    <strong>{option.name}</strong>
                    <span>{option.tagline}</span>
                  </span>
                  <span className="mk-plan-option-price">${signupPrice(option)}<small>/mo</small></span>
                </label>
              ))}
            </div>
            {submitError && <p className="mk-field-error" role="alert">{submitError}</p>}
            <div className="mk-step-actions">
              <button type="button" className="button button-secondary" onClick={() => setStep("account")}><ArrowLeft size={14} /> Back</button>
              <button type="button" className="button button-primary" onClick={continueFromPlan} disabled={submitting}>
                {submitting && <LoaderCircle size={15} className="spin" />}
                {hasTrial ? businessTrial ? "Review trial" : "Continue to payment" : "Create free account"}
              </button>
            </div>
          </>
        )}

        {step === "payment" && (
          <>
            <span className="section-kicker">CHECKOUT</span>
            <h1>Confirm your {plan.name} trial</h1>
            <div className="mk-demo-notice" role="note">
              <Info size={16} />
              <span><b>Demo mode:</b> no card is charged and no payment details are collected.</span>
            </div>
            <dl className="mk-summary">
              <div><dt>Plan</dt><dd>{plan.name} ({effectiveBilling})</dd></div>
              <div><dt>{businessTrial ? "Placeholder price" : "Price"}</dt><dd>${price}/mo{effectiveBilling === "annual" ? `, billed $${price * 12}/yr` : ""}</dd></div>
              <div><dt>Free trial</dt><dd>{plan.trialDays} days</dd></div>
              <div><dt>Due today</dt><dd><b>$0.00</b></dd></div>
            </dl>
            <p className="mk-secure"><ShieldCheck size={14} /> {businessTrial ? `Your demo switches to Free after ${plan.trialDays} days.` : "You can cancel anytime before the trial ends."}</p>
            {submitError && <p className="mk-field-error" role="alert">{submitError}</p>}
            <div className="mk-step-actions">
              <button type="button" className="button button-secondary" onClick={() => setStep("plan")} disabled={submitting}><ArrowLeft size={14} /> Back</button>
              <button type="button" className="button button-primary" onClick={() => void complete()} disabled={submitting}>
                {submitting && <LoaderCircle size={15} className="spin" />}{businessTrial ? plan.cta : "Confirm subscription"}
              </button>
            </div>
          </>
        )}

        {step === "success" && subscription && (
          <div className="mk-success">
            <CircleCheck size={44} className="mk-success-icon" />
            <h1>You're all set, {subscription.fullName.split(/\s+/)[0]}!</h1>
            <p>
              {subscription.trialEndsAt
                ? `Your ${getPlan(subscription.planId).name} trial for ${subscription.restaurantName} is active until ${formatDate(subscription.trialEndsAt)}.`
                : `${subscription.restaurantName} is on the Free plan.`}
            </p>
            <dl className="mk-summary">
              <div><dt>Account</dt><dd>{subscription.email}</dd></div>
              <div><dt>Plan</dt><dd>{getPlan(subscription.planId).name}{subscription.trialEndsAt ? " trial" : ""}</dd></div>
            </dl>
            <p className="mk-demo-hint">Demo account: it lives in this browser only. Sign in with your email and password to open your demo workspace.</p>
            <button type="button" className="button button-primary auth-submit" onClick={() => navigate("/login")}>Continue to sign in</button>
          </div>
        )}
      </section>
    </main>
  );
}
