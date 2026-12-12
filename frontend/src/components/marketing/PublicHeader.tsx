import { Waves } from "lucide-react";
import type { MouseEventHandler } from "react";

type PricingLinkProps = {
  pricingHref?: string;
  onPricingClick?: MouseEventHandler<HTMLAnchorElement>;
};

type PublicHeaderProps = PricingLinkProps & {
  active?: "landing" | "pricing";
};

export function PublicHeader({ active, pricingHref = "#/pricing", onPricingClick }: PublicHeaderProps) {
  return (
    <header className="mk-header">
      <div className="mk-container mk-header-inner">
        <a className="brand mk-brand" href="#/" aria-label="gather home">
          <span className="brand-mark"><Waves size={21} strokeWidth={2.5} /></span>
          <span className="brand-name">gather<span>.</span></span>
        </a>
        <nav className="mk-nav" aria-label="Main">
          <a href="#/" aria-current={active === "landing" ? "page" : undefined}>Product</a>
          <a href={pricingHref} aria-current={active === "pricing" ? "page" : undefined} onClick={onPricingClick}>Pricing</a>
        </nav>
        <div className="mk-header-actions">
          <a className="mk-link-button" href="#/login">Sign in</a>
          <a className="button button-primary mk-button" href="#/signup?plan=free">Start free</a>
        </div>
      </div>
    </header>
  );
}

export function PublicFooter({ pricingHref = "#/pricing", onPricingClick }: PricingLinkProps) {
  return (
    <footer className="mk-footer">
      <div className="mk-container mk-footer-inner">
        <a className="brand mk-brand" href="#/" aria-label="gather home">
          <span className="brand-mark"><Waves size={18} strokeWidth={2.5} /></span>
          <span className="brand-name">gather<span>.</span></span>
        </a>
        <nav className="mk-footer-links" aria-label="Footer">
          <a href="#/">Product</a>
          <a href={pricingHref} onClick={onPricingClick}>Pricing</a>
          <a href="#/login">Sign in</a>
        </nav>
        <span className="mk-footer-note">© {new Date().getFullYear()} gather. Review intelligence for restaurants.</span>
      </div>
    </footer>
  );
}
