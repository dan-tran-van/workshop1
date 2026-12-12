# Feature Gating & Usage Quotas

Basic per-restaurant plans (`FREE`, `PRO`, `BUSINESS`) with monthly quotas. There is **no payment
integration**: an administrator assigns the plan. All plan definitions live in
`api/app/services/entitlements.py`.

## Model

- `RestaurantSubscription` (`restaurant_subscriptions`): one row per restaurant with `plan` and optional
  `expires_at`. No row, or an expired row, means `FREE` (`Restaurant.plan` is the effective plan).
- `UsageRecord` (`usage_records`): monthly counter per `(restaurant_id, metric, period "YYYY-MM" UTC)`.
- Plans belong to the **restaurant**, not the user. Roles (`OWNER`/`ANALYST`/`ADMIN`) still decide *who*
  may call an endpoint; the plan decides *whether the restaurant has unlocked it*.
- Tables are created by `create_all`; no migration is needed. The plan is read from the DB on each
  request (not stored in the JWT), so an upgrade applies immediately.

## Tiers

Prices are display-only placeholders (`PLAN_PRICES_USD`); nothing is charged.

| | FREE ($0) | PRO ($49/mo) | BUSINESS ($149/mo) |
|---|---|---|---|
| Analyses / month (`analysis`) | 5 | 300 | unlimited |
| Pinned or manual competitors (`competitor_set`) | 2 | 15 | unlimited |
| Competitive set + criteria gap (`competitor_gap`) | yes | yes | yes |
| Gap explanations / month (`gap_explain`) | - | 100 | unlimited |
| Manager chat / month (`chat`) | - | 500 | unlimited |
| Playbook refreshes / month (`competitor_playbook`) | - | 30 | unlimited |
| Social visuals / month (`playbook_media`) | - | 5 | 3,000 (~100 / day) |
| Price-Power Radar (`price_power`), Strike Alerts (`strike_alerts`) | - | yes | yes |
| Text-to-speech (`tts`) | - | yes | yes |

Endpoints: `analysis` = `POST /restaurants/{id}/analyze`; `competitor_set` = `GET/PUT/DELETE .../competitors`, `/candidates`;
`competitor_gap` = `GET .../competitors/gap`; `gap_explain` = `POST .../gap/{aspect}/explain`; `chat` = `POST /restaurants/{id}/chat`;
`competitor_playbook` = `POST .../competitors/playbook`; `price_power` = `GET .../competitors/price-power`;
`strike_alerts` = `GET/PATCH .../competitors/strike-alerts`; `playbook_media` = `POST .../competitors/playbook/media`;
`tts` = `POST .../analyses/{id}/tts`.

### Enterprise roadmap (BUSINESS, planned, not implemented, not gated)

Listed in `ROADMAP_FEATURES` and returned as `roadmap` (`status: "planned"`) by `/entitlements` so the UI can show "coming soon":
audit logging, SSO / SAML, API keys and access, custom roles, data export, multi-location rollup, extended data retention,
priority support / SLA.

Not gated: reading reviews/analyses, `/notifications`, `/sync/*` (admin-only). Competitor capacity counts
`PINNED` + `MANUAL` selections; `DISMISSED` and system suggestions are free.

## Enforcement (`app/routers/gating.py`)

- `Depends(require_feature("..."))` — declare it **after** the role dependency. 404 if the restaurant is
  missing or not the owner's; otherwise **403** with
  `{"code": "FEATURE_NOT_IN_PLAN", "feature", "current_plan", "required_plan", "message"}`.
- `with metered(db, gate, "metric") as slot:` — reserves one unit atomically
  (`UPDATE ... WHERE count < limit`) and **429** `{"code": "QUOTA_EXCEEDED", "metric", "limit", "used", "plan", "resets_at"}`
  when exhausted. The unit is released if the call raises or `slot.refund = True`.
- `ensure_competitor_capacity(db, gate)` — **403** `COMPETITOR_LIMIT_REACHED`.
- Services (`app/services/*`) are untouched except for the new `entitlements.py`.

What counts against a quota:

| Metric | Charged when |
|---|---|
| `analyses` | a new `Analysis` row is produced (cache hits are refunded) |
| `playbook_refreshes` | the playbook is generated (cached responses, `cached: true`, are refunded) |
| `gap_explanations`, `chat_messages` | every successful call |
| `playbook_media` | every successful request (the in-memory image cache is not visible to the router) |

Failures (4xx/5xx raised inside the block) never consume quota. When a quota is exhausted the endpoint
returns 429 even if the answer would have been cached; existing analyses stay readable via
`GET /restaurants/{id}/analyses`.

## API

- `PUT /admin/restaurants/{id}/subscription` `{"plan": "PRO", "expires_at": null}` (ADMIN) and `GET` of the same path.
- `GET /plans` (public, no login) — every plan with `price_usd_per_month`, per-feature `included`, `quotas` (`limit` null = unlimited, 0 = not on plan), `competitor_limit`, plus the `roadmap`. Built from the same config as the gates, for the landing/pricing page.
- `GET /restaurants/{id}/entitlements` — plan, `price_usd_per_month`, `roadmap`, per-feature `enabled`/`required_plan`, quotas
  (`limit` null = unlimited, 0 = not on plan; `used`, `remaining`, `resets_at`) and competitor capacity.
- `RestaurantResponse.plan` is included in restaurant list/detail/create responses.

## Seed & tests

- `seed.py` gives the first restaurant `BUSINESS`, the second `PRO` and leaves the rest `FREE`
  (existing subscriptions are kept).
- `BackendTestCase.fixture_plan = "BUSINESS"` makes every restaurant BUSINESS in the other suites;
  `tests/test_feature_gating.py` sets it to `None` to use real subscription rows.

## Known limits / next steps

- Races between two simultaneous first-ever uses of a metric are handled by retrying the `UPDATE`
  after a unique-constraint conflict; there is no row locking beyond that.
- Replace `PUT /admin/.../subscription` with a billing webhook when payments are added; the gates stay as is.
