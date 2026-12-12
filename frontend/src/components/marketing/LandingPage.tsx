import {
  ArrowRight,
  BarChart3,
  Check,
  RefreshCw,
  Search,
  Sparkles,
  Star,
  Swords,
  TrendingUp,
  Zap,
} from "lucide-react";
import { SIGNUP_PLANS, type PlanCatalogueLoader } from "../../data/plans";
import { PublicFooter, PublicHeader } from "./PublicHeader";
import { usePlanCatalogue } from "./usePlanCatalogue";

const FEATURES = [
  { icon: <Sparkles size={20} />, title: "AI review insights", body: "Sentiment, aspect scores and prioritized fixes distilled from every guest review." },
  { icon: <Search size={20} />, title: "Semantic review search", body: "Ask \"slow service on weekends\" and find every review that means it, not just matches it." },
  { icon: <Swords size={20} />, title: "Market comparison", body: "Pin your competitive set and see exactly where you lead or trail on each criterion." },
  { icon: <Zap size={20} />, title: "Gap-to-Win playbook", body: "Turn competitor gaps into a concrete action plan and ready-to-post social content." },
  { icon: <TrendingUp size={20} />, title: "Menu Price-Power Radar", body: "Spot safe price raises, value leaks and counter-special opportunities on your menu." },
  { icon: <RefreshCw size={20} />, title: "Google review sync", body: "Sync weekly on Free or daily on Pro. Pro flags new low-rated reviews after each sync." },
];

const STEPS = [
  { title: "Connect your locations", body: "Add your restaurants from Google Maps in seconds." },
  { title: "Let gather read guest feedback", body: "We analyze and score the reviews you sync from Google." },
  { title: "Act on what matters", body: "Get prioritized improvements and win back guests from competitors." },
];

export function LandingPage({ loadPlans }: { loadPlans: PlanCatalogueLoader }) {
  const catalogue = usePlanCatalogue(loadPlans);

  return (
    <div className="mk-page mk-landing">
      <PublicHeader active="landing" />
      <main>
        <section className="mk-hero">
          <div className="mk-container mk-hero-inner">
            <div className="mk-hero-copy">
              <span className="mk-pill"><Sparkles size={13} /> Review intelligence for restaurants</span>
              <h1>Hear every guest.<br /><span>Win every table.</span></h1>
              <p>gather turns thousands of Google reviews into clear priorities, competitor gaps and pricing moves, so your team knows exactly what to fix next.</p>
              <div className="mk-hero-actions">
                <a className="button button-primary mk-button-lg" href="#/signup?plan=free">Start free <ArrowRight size={16} /></a>
                <a className="button button-secondary mk-button-lg" href="#/pricing">See pricing</a>
              </div>
              <ul className="mk-hero-checks">
                <li><Check size={14} /> Free plan forever</li>
                <li><Check size={14} /> No credit card required</li>
                <li><Check size={14} /> Set up in 5 minutes</li>
              </ul>
            </div>
            <div className="mk-hero-visual" aria-hidden="true">
              <div className="mk-mock-card">
                <div className="mk-mock-head">
                  <strong>Hearth &amp; Honey</strong>
                  <span className="mk-mock-rating"><Star size={13} fill="currentColor" /> 4.6</span>
                </div>
                <div className="mk-mock-bars">
                  {[["Food", 92], ["Service", 74], ["Ambience", 85], ["Value", 61]].map(([label, value]) => (
                    <div className="mk-mock-bar" key={label}>
                      <span>{label}</span>
                      <div><i style={{ width: `${value}%` }} /></div>
                      <b>{value}</b>
                    </div>
                  ))}
                </div>
                <div className="mk-mock-insight">
                  <BarChart3 size={15} />
                  <span><b>Top priority:</b> weekend wait times are dragging Service down 12 pts.</span>
                </div>
              </div>
            </div>
          </div>
        </section>

        <section className="mk-section" id="features">
          <div className="mk-container">
            <div className="mk-section-head">
              <span className="section-kicker">EVERYTHING IN ONE PLACE</span>
              <h2>From raw reviews to your next best move</h2>
              <p>Every tool your managers need to understand guests and outperform the restaurant down the street.</p>
            </div>
            <div className="mk-feature-grid">
              {FEATURES.map((feature) => (
                <article className="mk-feature" key={feature.title}>
                  <span className="mk-feature-icon">{feature.icon}</span>
                  <h3>{feature.title}</h3>
                  <p>{feature.body}</p>
                </article>
              ))}
            </div>
          </div>
        </section>

        <section className="mk-section mk-section-tinted">
          <div className="mk-container">
            <div className="mk-section-head">
              <span className="section-kicker">HOW IT WORKS</span>
              <h2>Up and running before the dinner rush</h2>
            </div>
            <ol className="mk-steps">
              {STEPS.map((step, index) => (
                <li key={step.title}>
                  <span className="mk-step-number">{index + 1}</span>
                  <h3>{step.title}</h3>
                  <p>{step.body}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section className="mk-section">
          <div className="mk-container">
            <div className="mk-section-head">
              <span className="section-kicker">PRICING</span>
              <h2>Start free, upgrade when you grow</h2>
            </div>
            <div className="mk-teaser-grid">
              {SIGNUP_PLANS.map((plan) => {
                const price = catalogue.find(({ plan: id }) => id.toLowerCase() === plan.id)?.price_usd_per_month ?? plan.monthlyPrice;
                return (
                  <article className={`mk-teaser${plan.highlighted ? " highlighted" : ""}`} key={plan.id} aria-label={`${plan.name} plan`}>
                    <h3>{plan.name}</h3>
                    <div>
                      <p className="mk-teaser-price">${price}<span>/mo</span></p>
                      <p className="mk-teaser-billing">
                        {price === 0 ? "Free forever" : "Billed monthly"}
                      </p>
                    </div>
                    <p>{plan.tagline}</p>
                    <a className={`button ${plan.highlighted ? "button-primary" : "button-secondary"} mk-button`} href={`#/signup?plan=${plan.id}`}>{plan.cta}</a>
                    {plan.trialDays > 0 && <p className="mk-plan-disclosure">Demo trial. No payment collected.</p>}
                  </article>
                );
              })}
            </div>
            <p className="mk-center"><a className="mk-text-link" href="#/pricing?section=compare">Compare all plan features <ArrowRight size={14} /></a></p>
          </div>
        </section>

        <section className="mk-cta">
          <div className="mk-container mk-cta-inner">
            <h2>Ready to hear what your guests are really saying?</h2>
            <a className="button mk-button-lg mk-button-invert" href="#/signup?plan=free">Create your free account <ArrowRight size={16} /></a>
          </div>
        </section>
      </main>
      <PublicFooter />
    </div>
  );
}
