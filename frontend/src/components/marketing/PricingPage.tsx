import { useEffect, useLayoutEffect, useRef, useState, type MouseEvent } from "react";
import { BUSINESS_TIER, PLAN_COMPARISON, PLANS, PRICING_TIERS, comparisonLabel, getPlan, planPrice, type BillingCycle, type CataloguePlan } from "../../data/plans";
import { PublicFooter, PublicHeader } from "./PublicHeader";

const FAQ = [
  { q: "Is the Free plan really free?", a: "Yes. The Free plan has no time limit and never asks for a card." },
  { q: "What happens after the Pro trial?", a: "The 14-day trial is simulated. It never starts a paid subscription." },
  { q: "Can I try Pro from a Free workspace?", a: "Yes. Open Plan & usage in your Free workspace to start a demo Pro trial." },
  { q: "Do I need a card to try Pro?", a: "No. Demo checkout shows the selected price and billing cycle without collecting payment details." },
];

function focusHeading(heading: HTMLHeadingElement | null, compare: boolean) {
  heading?.focus({ preventScroll: true });
  if (compare) heading?.scrollIntoView({ block: "start" });
  else window.scrollTo(0, 0);
}

type PricingPageProps = {
  params: URLSearchParams;
  loadPlans: (signal: AbortSignal) => Promise<{ plans: CataloguePlan[] }>;
};

export function PricingPage({ params, loadPlans }: PricingPageProps) {
  const billing = params.get("billing") === "annual" ? "annual" : "monthly";
  const compare = params.get("section") === "compare";
  const pricingHref = billing === "annual" ? "#/pricing?billing=annual" : "#/pricing";
  const comparisonHref = billing === "annual" ? "#/pricing?billing=annual&section=compare" : "#/pricing?section=compare";
  const pricingHeading = useRef<HTMLHeadingElement>(null);
  const comparisonHeading = useRef<HTMLHeadingElement>(null);
  const proPrice = planPrice(getPlan("pro"), billing);
  const [catalogue, setCatalogue] = useState<CataloguePlan[]>([]);
  const plansByTier = new Map(catalogue.map((plan) => [plan.plan, plan]));
  const tiers = PRICING_TIERS.map((tier) => ({
    ...tier,
    plan: plansByTier.get(tier.id),
  }));
  const businessPrice = plansByTier.get(BUSINESS_TIER.id)?.price_usd_per_month ?? BUSINESS_TIER.monthlyPrice;

  useEffect(() => {
    const controller = new AbortController();
    loadPlans(controller.signal)
      .then(({ plans }) => {
        if (!controller.signal.aborted && Array.isArray(plans)) setCatalogue(plans);
      })
      .catch(() => {
        // The standalone demo keeps the published comparison if the API is unavailable.
      });
    return () => controller.abort();
  }, [loadPlans]);

  useLayoutEffect(() => {
    focusHeading(compare ? comparisonHeading.current : pricingHeading.current, compare);
  }, [compare]);

  function selectBilling(nextBilling: BillingCycle) {
    if (nextBilling === billing) return;
    const nextParams = new URLSearchParams(params);
    if (nextBilling === "annual") nextParams.set("billing", "annual");
    else nextParams.delete("billing");
    const query = nextParams.toString();
    window.location.replace(query ? `#/pricing?${query}` : "#/pricing");
  }

  function onPricingClick(event: MouseEvent<HTMLAnchorElement>) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    if (event.currentTarget.hash !== window.location.hash) return;
    event.preventDefault();
    focusHeading(compare ? comparisonHeading.current : pricingHeading.current, compare);
  }

  return (
    <div className="mk-page">
      <PublicHeader active="pricing" pricingHref={pricingHref} onPricingClick={onPricingClick} />
      <main>
        <section className="mk-hero mk-hero-compact">
          <div className="mk-container mk-section-head">
            <span className="section-kicker">PRICING</span>
            <h1 ref={pricingHeading} tabIndex={-1}>Simple pricing for every kitchen</h1>
            <p>Try Free or Pro in the demo, or compare all three plans below.</p>
            <div className="mk-billing-toggle" role="group" aria-label="Billing cycle">
              <button type="button" aria-pressed={billing === "monthly"} className={billing === "monthly" ? "active" : undefined} onClick={() => selectBilling("monthly")}>Monthly</button>
              <button type="button" aria-pressed={billing === "annual"} className={billing === "annual" ? "active" : undefined} onClick={() => selectBilling("annual")}>Annual <span className="mk-save">Save 20%</span></button>
            </div>
            <p className="sr-only" role="status" aria-atomic="true">
              Pro is ${proPrice} per month{billing === "annual" ? `, billed $${proPrice * 12} yearly.` : ", billed monthly."}
            </p>
          </div>
        </section>

        <section className="mk-section mk-section-flush">
          <div className="mk-container mk-plan-grid">
            {PLANS.map((plan) => {
              const price = planPrice(plan, billing);
              return (
                <article className={`mk-plan${plan.highlighted ? " highlighted" : ""}`} key={plan.id} aria-label={`${plan.name} plan`}>
                  {plan.highlighted && <span className="mk-plan-badge">Most popular</span>}
                  <h2>{plan.name}</h2>
                  <p className="mk-plan-tagline">{plan.tagline}</p>
                  <p className="mk-plan-price" data-testid={`price-${plan.id}`}>
                    ${price}<span>/mo</span>
                  </p>
                  <p className="mk-plan-billing">
                    {price === 0 ? "Free forever" : billing === "annual" ? `Billed $${price * 12} yearly` : "Billed monthly"}
                  </p>
                  <a className={`button ${plan.highlighted ? "button-primary" : "button-secondary"} mk-button-lg mk-plan-cta`} href={`#/signup?plan=${plan.id}&billing=${billing}`}>{plan.cta}</a>
                  {plan.trialDays > 0 && <p className="mk-plan-disclosure">Demo trial. No payment collected.</p>}
                </article>
              );
            })}
            <article className="mk-plan" aria-label="Business plan">
              <h2>Business</h2>
              <p className="mk-plan-tagline">For teams that need unlimited analyses and more social visuals.</p>
              <p className="mk-plan-price" data-testid="price-business">${businessPrice}<span>/mo</span></p>
              <p className="mk-plan-billing">Placeholder monthly price</p>
              <a className="button button-secondary mk-button-lg mk-plan-cta" href={comparisonHref} onClick={onPricingClick}>Compare Business features</a>
              <p className="mk-plan-disclosure">Assigned by a workspace administrator.</p>
            </article>
          </div>
        </section>

        <section className="mk-section">
          <div className="mk-container">
            <div className="mk-section-head">
              <h2 id="compare-plans" ref={comparisonHeading} tabIndex={-1}>Compare plans</h2>
              <p id="compare-prices">Placeholder monthly prices. An administrator assigns plans to restaurants.</p>
            </div>
            <div className="mk-table-wrap">
              <table className="mk-compare" aria-labelledby="compare-plans" aria-describedby="compare-prices">
                <thead>
                  <tr>
                    <th scope="col">Feature</th>
                    {tiers.map(({ id, name, monthlyPrice, plan }) => {
                      const price = plan?.price_usd_per_month ?? monthlyPrice;
                      return <th scope="col" key={id}>{name} <span>${price}{price > 0 ? "/mo" : ""}</span></th>;
                    })}
                  </tr>
                </thead>
                <tbody>
                  {PLAN_COMPARISON.map((row) => (
                    <tr key={row.label}>
                      <th scope="row">{row.label}</th>
                      {tiers.map(({ id, plan }, index) => <td key={id}>{comparisonLabel(row, index, plan)}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </section>

        <section className="mk-section mk-section-tinted">
          <div className="mk-container mk-faq">
            <div className="mk-section-head"><h2>Frequently asked questions</h2></div>
            {FAQ.map((item) => (
              <details key={item.q}>
                <summary>{item.q}</summary>
                <p>{item.a}</p>
              </details>
            ))}
          </div>
        </section>
      </main>
      <PublicFooter pricingHref={pricingHref} onPricingClick={onPricingClick} />
    </div>
  );
}
