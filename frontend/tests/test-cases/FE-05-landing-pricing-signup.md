# FE-05 — Landing, Pricing & Mocked Subscription Signup

- **Scope** Public marketing pages and frontend-only signup flow
- **Priority** P2
- **Automated by** `tests/e2e/marketing.spec.ts`

> Subscription signup is simulated in the browser. The plan is stored in `localStorage` under `gather-demo-accounts`. No payment is collected.

## FE-21 [P2] — Landing page and navigation
1. Open `/` while signed out → the landing hero "Hear every guest. Win every table." is shown.
2. Click **Pricing** → URL becomes `#/pricing`.
3. Click **Sign in** → the existing "Welcome back" login screen is shown; **Back to home** returns to the landing page.
4. Activate **Compare all plan features** with Enter → focus moves to **Compare plans**, and the table scrolls into view.

## FE-22 [P2] — Pricing billing toggle
1. Open `#/pricing` → Pro shows `$49/mo`, Free shows `$0/mo`.
2. Toggle **Annual** → Pro shows `$39/mo` billed `$468` yearly.
3. Open the Pro signup form and use Browser Back → **Annual** remains selected.
4. At 390 × 844, both plans' prices and signup buttons are in view. At 320 px, both public pages fit without horizontal page scrolling.

## FE-23 [P2] — Free signup
1. Click **Start free** → account step.
2. Submit empty → inline validation errors for each field.
3. Fill valid details → plan step with Free preselected → **Create free account**.
4. Success screen shows the Free plan; `localStorage` holds `planId: "free"` and no password.

## FE-24 [P2] — Pro trial signup (mocked checkout)
1. From the landing page, confirm that Pro shows `$39/mo` billed `$468` yearly or `$49` billed monthly. Click **Start 14-day Pro trial** and check that the demo notice appears before the account fields.
2. Complete the account step → Pro preselected → **Continue to payment**.
3. Payment step shows the demo notice, the annual price of `$39/mo` billed `$468` yearly, and $0.00 due today.
4. **Confirm subscription** → success screen shows the trial end date (today + 14 days).

## FE-25 [P3] — Plan badge in dashboard
1. After a mocked signup, sign in with the demo account credentials.
2. The sidebar workspace card shows a "Free plan" or "Pro trial" badge.

## FE-26 [P1] — Free tier: subscribe → register → login → quota
**Automated by:** `tests/e2e/subscription-flow.spec.ts`

Demo accounts live in this browser only (`localStorage` key `gather-demo-accounts`, password stored as a SHA-256 hash). Signing in with one opens a demo workspace served by the in-browser mock API (`src/demo/mockApi.ts`), with one location of 40 sample reviews.

1. Landing → **Start free** → register → **Create free account** → **Continue to sign in**.
2. Sign in with a wrong password → "Invalid email or password."
3. Sign in with the right password → sidebar badge "Free plan".
4. **Plan & usage** → Locations `1 / 1`, Reviews analyzed `0 / 100`.
5. Analyze twice (40 + 40 reviews) → third analysis opens **Upgrade to Pro** ("only 20 of your 100 monthly reviews are left"). Usage shows `80 / 100`.
6. **Add restaurant** → upgrade dialog (location limit).
7. **Market comparison** → "Market comparison is a Pro feature".
8. **Upgrade to Pro** → page unlocks, badge "Pro trial", usage `80 used · Unlimited`, locations `1 / 10`.

## FE-27 [P1] — Pro tier: subscribe → register → login → quota
1. Pricing → **Start 14-day Pro trial** → register → demo checkout → **Confirm subscription** → sign in.
2. Badge "Pro trial"; **Plan & usage** shows `1 / 10` locations and `0 used · Unlimited`.
3. Analyze three times (120 reviews) → no upgrade prompt.
4. Add a second restaurant → locations `2 / 10`, reviews `120 used · Unlimited`.
5. **Market comparison** loads sample competitors (e.g. "Saffron Table").

## FE-28 [P2] — Demo session persistence
1. Sign in with a demo account and reload → still signed in.
2. **Sign out** → returns to the sign-in screen.
