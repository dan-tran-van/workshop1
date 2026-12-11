# Menu Price-Power Radar & Sync-Triggered Strike Alerts

Phase 2 extends the competitive intelligence suite with two revenue-protecting capabilities:

1. **Menu Price-Power Radar (`GET /restaurants/{id}/competitors/price-power`)**: Uses Pinecone Dual-Side RAG + `gpt-4o-mini` to compare your `food` and `price` sentiment against pinned competitors, classifying items into:
   - `SAFE_PRICE_RAISE`: High food praise with minimal price friction while rivals lag.
   - `VALUE_LEAK`: Own price/portion complaints needing a bundle or portion adjustment.
   - `COUNTER_SPECIAL`: Rival price+food complaints you can capture with a high-value special.
2. **Sync-Triggered Strike Alerts (`GET/PATCH /restaurants/{id}/competitors/strike-alerts`)**: Automatically detects clusters of `>= 3` low-rated reviews (`<= 3.0★`) on the same aspect for a pinned competitor within `7` days after `sync.py` commits new Google reviews.

> **Required Integrations:** `GET /competitors/price-power` requires `OPENAI_API_KEY`, `PINECONE_API_KEY`, and `PINECONE_INDEX_NAME` (`503 Service Unavailable` when missing). Strike alert detection runs deterministically after sync commits and never fails a completed `SyncRun`.

---

## Presentation-Ready Diagrams

- Menu Price-Power Radar flow: [price-power-flow.jpg](file:///home/dan/Documents/projects/workshops/docs/price-power-flow.jpg)
- Sync-Triggered Strike Alerts flow: [strike-alerts-flow.jpg](file:///home/dan/Documents/projects/workshops/docs/strike-alerts-flow.jpg)

---

## Flow Diagrams

### 1. Menu Price-Power Radar
```mermaid
flowchart TD
    Req["GET /competitors/price-power?window_days=90"] --> Load["Load Own + Pinned Rival Reviews"]
    Load --> Filter["Pinecone RAG: Food + Price Signals<br/>(Own vs Rivals)"]
    Filter --> Classify{"Classify Perceived Value"}

    Classify -- "High food, low price friction" --> Raise["SAFE_PRICE_RAISE<br/>(Margin headroom)"]
    Classify -- "Own price/portion friction" --> Leak["VALUE_LEAK<br/>(Fix portion or bundle)"]
    Classify -- "Rival price+food weakness" --> Counter["COUNTER_SPECIAL<br/>(Value-driven special)"]

    Raise --> Synth["GPT-4o-mini Grounded Synthesis<br/>(+ Cited Review IDs)"]
    Leak --> Synth
    Counter --> Synth
    Synth --> Resp["Return PricePowerResponse"]
```

### 2. Sync-Triggered Strike Alerts (`sync.py` -> `notifications.py`)
```mermaid
flowchart TD
    SyncCommit["sync.py: SyncRun commits new Google reviews"] --> CheckRivals["Find restaurants pinning any<br/>newly-updated competitor_id"]
    CheckRivals --> Cluster{"Competitor has >= 3 reviews<br/>(rating <= 3.0) on same aspect<br/>in last 7 days?"}
    Cluster -- "No" --> Done["No alert created"]
    Cluster -- "Yes" --> Dedupe{"UNREAD alert already exists<br/>in window?"}
    Dedupe -- "Yes" --> Done
    Dedupe -- "No" --> Create["Record CompetitorStrikeAlert<br/>(Isolated try/except: never fails SyncRun)"]
```

---

## User Story

> **As a** Restaurant Owner,  
> **I want to** know which dishes have safe pricing power, where guests feel price/portion friction, and get alerted automatically when a nearby rival suffers a sudden wave of complaints,  
> **So that** I can protect margins and launch timely promotions before competitors react.

### Acceptance Criteria
1. **Price-Power Radar**: `GET /restaurants/{id}/competitors/price-power` returns categorized `SAFE_PRICE_RAISE`, `VALUE_LEAK`, and `COUNTER_SPECIAL` items with cited `own` and `rival` review IDs (`503` if AI/Pinecone unconfigured, `422` if insufficient data).
2. **Automatic Strike Alerts**: When `sync.py` commits `>= 3` low-rated (`<= 3.0★`) reviews on the same aspect for a `PINNED`/`MANUAL` competitor within 7 days, an `UNREAD` `CompetitorStrikeAlert` is created (deduplicated per window).
3. **Alert Management**: Owners/analysts can list alerts (`GET /competitors/strike-alerts?status=UNREAD`) and mark them `ACTIONED` or `DISMISSED` (`PATCH /competitors/strike-alerts/{alert_id}`).

---

## Frontend Implementation & Design Guide

> **Note:** Backend-only in this phase—no files in `frontend/` have been modified.

- **Price-Power Tab**: Add a **Price-Power Radar** card group inside `MarketComparison.tsx` color-coded by category (`SAFE_PRICE_RAISE` green, `VALUE_LEAK` coral, `COUNTER_SPECIAL` amber).
- **Strike Alert Banner**: Poll or load `GET /restaurants/{id}/competitors/strike-alerts?status=UNREAD` on the restaurant header; show a dismissible banner with a **"Launch Playbook"** CTA that opens `GapToWinPlaybook` and calls `PATCH /strike-alerts/{alert_id}` with `{"status": "ACTIONED"}`.

---

## Future Subscription & Metering Hooks

- Gate `GET /competitors/price-power` and `GET /competitors/strike-alerts` at the router level in `api/app/routers/competitors.py` with `Depends(require_feature(...))` when adding Pro/Growth plans.
