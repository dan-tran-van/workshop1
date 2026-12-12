# Gap-to-Win Playbook & Social Media Visuals

The **Gap-to-Win Playbook** (`POST /restaurants/{id}/competitors/playbook`) turns your market-comparison gap table into an actionable competitive strategy:

1. Identifies **attackable rival weaknesses** (aspects marked `ATTACK` or positive-gap aspects where pinned competitors have recent `1–3★` complaints).
2. Runs **Dual-Side RAG** via **Pinecone** semantic search (`search_reviews`) to pair rival complaints with your own `4–5★` proof quotes.
3. Synthesizes **operational moves** and **non-disparaging marketing copy** (`GOOGLE_POST`, `SOCIAL_CAPTION`, `MENU_CALLOUT`) with ready-to-use `image_prompt` and `overlay_text` via **OpenAI + LangGraph**.
4. Generates **on-demand social visuals** (`POST /restaurants/{id}/competitors/playbook/media`) using OpenAI **`gpt-image-2.6`** (configurable via `OPENAI_IMAGE_MODEL`; `1024x1024` for `1:1`, `1536x1024` for `16:9`, returned as `image/png`), with a branded SVG quote-card fallback (`image/svg+xml`) on upstream image errors.

> **Required Integrations:** Phase 1 requires `OPENAI_API_KEY`, `PINECONE_API_KEY`, and `PINECONE_INDEX_NAME` to be configured. Missing configuration returns `503 Service Unavailable`.

---

## Presentation-Ready Diagrams

- Architecture overview: [gap-to-win-architecture.jpg](file:///home/dan/Documents/projects/workshops/docs/gap-to-win-architecture.jpg)
- LangGraph StateGraph flow: [gap-to-win-langgraph-flow.jpg](file:///home/dan/Documents/projects/workshops/docs/gap-to-win-langgraph-flow.jpg)

---

## Docker Quickstart & Setup Guide

### 1. Configure `.env`
Copy `.env.example` to `.env` in the repository root and set your AI and Pinecone credentials:
```bash
cp .env.example .env
```
Required variables in `.env`:
```env
OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-4o-mini
OPENAI_EMBEDDING_MODEL=text-embedding-3-small
OPENAI_IMAGE_MODEL=gpt-image-2.6
PINECONE_API_KEY=pcsk_...
PINECONE_INDEX_NAME=your-index-name
PINECONE_NAMESPACE=review-embeddings
```
Ensure your Pinecone index uses **cosine** similarity and **1536** dimensions (for `text-embedding-3-small`).

### 2. Build & Start Services
```bash
# Build API image (includes langgraph>=0.2.0) and start FastAPI on :8000
docker compose up --build -d
```

### 3. Seed Data & Backfill Pinecone Vectors
```bash
# Seed sample restaurants, users, and reviews
docker compose run --rm seed

# Embed all reviews into Pinecone
docker compose run --rm backfill-embeddings
```

### 4. Run Tests in Docker
```bash
docker compose run --rm test
```

### 5. Exercise the Endpoints
1. Authenticate at `POST http://localhost:8000/auth/login` (see `http://localhost:8000/docs`).
2. Generate a playbook: `POST http://localhost:8000/restaurants/1/competitors/playbook` with `{"window_days": 60, "force_refresh": false}`.
3. Generate a social visual: `POST http://localhost:8000/restaurants/1/competitors/playbook/media` using the `headline`, `overlay_text`, and `image_prompt` returned by the playbook.

---

## Owner Experience & Sequence

```mermaid
sequenceDiagram
    actor Owner as Restaurant Owner
    participant API as FastAPI Router
    participant DB as SQLite Cache
    participant Graph as LangGraph Playbook
    participant RAG as Pinecone Vector DB
    participant LLM as OpenAI Chat (llm.py)
    participant Img as OpenAI gpt-image-2.6 (PNG)

    Owner->>API: 1. POST /competitors/playbook (tone, custom_prompt)
    API->>DB: Check CompetitorPlaybook cache
    alt Cache Hit (no new reviews or rival changes)
        DB-->>Owner: Return cached playbook instantly ($0)
    else Cache Miss
        API->>Graph: Run StateGraph
        Graph->>RAG: Fetch rival 1-3★ complaints & your 4-5★ proof
        RAG-->>Graph: Grounded review quotes (with review_ids)
        Graph->>LLM: Synthesize moves + social copy + image_prompt
        LLM-->>Graph: Structured JSON (verified against review_ids)
        Graph->>DB: Save to CompetitorPlaybook
        DB-->>Owner: Return playbook + marketing copy + image_prompt
    end

    Note over Owner,Img: Only when owner clicks "Generate Visual"
    Owner->>API: 2. POST /competitors/playbook/media (tone, custom_prompt)
    API->>Img: Check in-memory cache -> generate 1:1 or 16:9 PNG
    Img-->>Owner: Return PNG (or SVG quote card on upstream error)
```

---

## LangGraph `StateGraph` (`api/app/services/playbook.py`)

```mermaid
flowchart TD
    Start(["Start: restaurant_id + window_days + tone + custom_prompt"]) --> N1["Node 1: score_gaps<br/>Load PINNED/MANUAL rivals + ATTACK aspects"]
    N1 --> C1{"Enough rival<br/>complaint data?"}
    C1 -- "No" --> EndErr(["422 InsufficientDataError"])
    C1 -- "Yes" --> N2["Node 2: retrieve_dual_rag<br/>Pinecone: Rival 1-3★ vs Own 4-5★"]

    N2 --> N3["Node 3: extract_patterns<br/>Group by (Dish, Shift/Time, RootCause)"]
    N3 --> N4["Node 4: synthesize_playbook<br/>Guest-First + Tone + Custom Prompt (PlaybookLLMOutput)"]

    N4 --> N5["Node 5: verify_grounding_and_policy<br/>1. All cited review_ids in retrieved pool?<br/>2. Zero competitor names in promo copy?"]
    N5 --> C3{"Valid?"}
    C3 -- "No (retry_count == 0)" --> N4
    C3 -- "No (retry_count >= 1)" --> N6["Node 6: heuristic_fallback"]
    C3 -- "Yes" --> EndOK(["Return & Cache Playbook"])
    N6 --> EndOK
```

---

## Guardrails & Brand-First Philosophy

- **Guest-First, Long-Term Focus**: Competitor gaps are used quietly as behind-the-scenes strategic context—public marketing copy stays warm, welcoming, and focused on hospitality and guest trust rather than attacking rivals.
- **Tone & Custom Prompt Controls**: Owners can set `tone` (`hospitality` [default], `celebratory`, `storytelling`, `value_focused`, `playful`, `confident`) and an optional `custom_prompt` on both `POST /playbook` and `POST /playbook/media`. Custom prompts guide creative style/theme only and never override grounding or non-disparagement rules. The custom prompt is sent to the model as the owner's creative brief (every marketing asset and `image_prompt` must reflect it), the rule-based fallback also applies tone-specific copy and the brief (rival names and attack phrases are stripped), the SVG quote card uses a tone palette, and the response echoes `tone` and `custom_prompt` so the dashboard can show what was applied and flag when the inputs have changed since the last generation.
- **Citation & Non-Disparagement Verifier**: Every `cited_review_id` must come from the retrieved Pinecone pool, and competitor names are blocked from all marketing copy (`headline`, `body`, `overlay_text`).

---

## User Story

> **As a** Restaurant Owner (or Analyst),  
> **I want to** generate an evidence-backed **Gap-to-Win Playbook** and ready-to-post social media visuals from my competitors' weakest aspects,  
> **So that** I can capture dissatisfied local diners this week without manually reading hundreds of competitor reviews or guessing marketing copy.

### Acceptance Criteria
1. **Access**: Available to `OWNER` (for their own restaurants) and `ANALYST` (any restaurant) from the Market Comparison view (`MarketComparison.tsx` / `CriteriaComparison.tsx`). Hidden or disabled for `ADMIN`.
2. **Playbook Generation**: Clicking **Generate Playbook** calls `POST /restaurants/{id}/competitors/playbook` with `window_days` (default `60`), `tone` (default `"hospitality"`), and optional `custom_prompt`, displaying:
   - **Rival Weaknesses**: Competitor name, aspect, score gap, shift/dish pattern, summary, and clickable cited rival review quotes.
   - **Operational Moves**: Actionable steps for the floor/kitchen this week.
   - **Marketing Assets**: Ready-to-copy `GOOGLE_POST`, `SOCIAL_CAPTION`, and `MENU_CALLOUT` cards (never naming competitors) paired with cited 4–5★ own reviews.
3. **Cache Transparency & Refresh**: Shows a `"Cached"` badge when `cached: true` and provides a **Refresh** button (`force_refresh: true`).
4. **On-Demand Social Visuals**: Each marketing card has a **Generate Visual** button (`1:1` or `16:9`) that calls `POST /restaurants/{id}/competitors/playbook/media`, renders the returned PNG/SVG preview, and offers a **Download** button.
5. **Clear Error States**:
   - `422`: Shows an inline prompt explaining that at least one scored competitor with low-rated reviews is needed.
   - `503`: Shows a configuration banner noting that OpenAI and Pinecone must be configured on the backend.

---

## Frontend Implementation & Design Guide

> **Note:** Backend-only in this phase—no files in `frontend/` have been modified yet. Use the guide below when implementing the UI.

### 1. Where It Fits
- **Entry Point**: Add a **"Gap-to-Win Playbook"** section or tab inside `frontend/src/components/MarketComparison.tsx` (right below `CriteriaComparison.tsx` where `ATTACK` rows are already highlighted).
- **New Component**: Create `frontend/src/components/GapToWinPlaybook.tsx`.
- **Types**: Add `PlaybookResponse`, `RivalWeaknessItem`, `OperationalMoveItem`, `MarketingAssetItem`, `PlaybookEvidenceQuote`, and `PlaybookMediaRequest` in `frontend/src/types/`.

### 2. API Calls & State Handling
1. **Generate / Load Playbook**:
   ```ts
   POST /restaurants/${restaurantId}/competitors/playbook
   Body: { window_days: 60, force_refresh: false, tone: "hospitality", custom_prompt?: string }
   ```
   - Show a skeleton loader while running (`2–4s` on cache miss; instant on `cached: true`).
   - Map `evidence` into a `Map<number, PlaybookEvidenceQuote>` so clicking any `cited_review_ids` or `cited_own_review_ids` chip expands the exact guest quote inline.
2. **Lazy Media Generation (Per Marketing Card)**:
   ```ts
   POST /restaurants/${restaurantId}/competitors/playbook/media
   Body: { channel, headline, overlay_text, image_prompt, quote_text, aspect_ratio, tone, custom_prompt? }
   ```
   - Fetch as `response.blob()`, convert via `URL.createObjectURL(blob)`, and render in an `<img>` preview with a `<a download="campaign.png">` button (revoke object URLs on unmount).
   - Default `aspect_ratio` to `"1:1"` for `SOCIAL_CAPTION` and `"16:9"` for `GOOGLE_POST`.

### 3. UI Layout & Design Recommendations
- **Header Bar**: Window selector (`30d` / `60d` / `90d`), **Tone selector** (`Hospitality`, `Celebratory`, `Storytelling`, `Value-Focused`, `Playful`, `Confident`), collapsible **Custom Prompt / Creative Direction** input, `"Cached"` pill + timestamp, and **Refresh Playbook** button.
- **3-Column / Stacked Cards**:
  1. **Rival Bleeding Points** (amber/coral accent): Highlight `shift_or_dish_pattern` as a pill (e.g., `Friday dinner`) and `score_gap` badge (e.g., `+1.35★ lead`).
  2. **This Week's Ops Moves** (slate/navy checklist): Clear action + expected impact.
  3. **Counter-Marketing & Visuals** (emerald/gold accent): Copy-to-clipboard button for `headline` + `body`, `overlay_text` preview badge, and **Generate Visual (`1:1` / `16:9`)** button with inline image preview.

---

## Subscription & Metering Hooks

Implemented in `docs/feature-gating.md` (`require_feature("competitor_playbook")`, `require_feature("playbook_media")`, `metered(...)`). Original design notes:
- **Router-Level Gating**: Add a FastAPI dependency (e.g. `Depends(require_feature("competitor_playbook"))` and `Depends(require_feature("playbook_media"))`) alongside `view_roles` in `api/app/routers/competitors.py`—no changes are needed inside `app/services/playbook.py`.
- **Recommended Metering**: Meter uncached `POST /competitors/playbook/media` (`gpt-image-2.6`) calls and `force_refresh=true` playbook regenerations; cached `competitor_playbooks` reads and in-memory media hits cost \$0.
