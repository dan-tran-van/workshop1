# Claude Code Guidelines (workshop1)

Repository guidelines and commands for Claude Code agents.

## Quick Commands

```bash
# Docker local development (Recommended)
docker compose up --build
docker compose run --rm seed
docker compose run --rm test
docker compose down

# Run unit tests locally
./api/.venv/bin/python -m unittest discover -s api/tests -v

# Run development server locally
cd api && ./venv/bin/uvicorn app.main:app --reload --port 8000

# Seed SQLite database locally
./api/.venv/bin/python api/seed.py

# Install dependencies locally
cd api && pip install -r requirements.txt
```

## Architecture & Codebase

- **Backend (`api/`)**: FastAPI + SQLAlchemy 2.0 + SQLite (`data.db`).
  - `app/models.py`: SQLAlchemy models (`User`, `Restaurant`, `Review`, `Analysis`, `CompetitorSelection`, `CompetitorPlaybook`, `CompetitorStrikeAlert`, `SyncTarget`, `SyncRun`, `Notification`, `RestaurantSubscription`, `UsageRecord`).
  - `app/schemas.py`: Pydantic v2 schemas.
  - `app/services/llm.py`: LangChain layer, the only module that builds chat/embedding models (`ChatOpenAI`, `OpenAIEmbeddings`) and the structured-output chain. Services never import the `openai` SDK directly. Diagram: `docs/langchain-migration.md`.
  - `app/services/analysis.py`: LLM (LangChain) review sentiment & aspect breakdown analysis with caching and heuristic fallback.
  - `app/services/sync.py`: Google Places review sync with mock support.
  - `app/services/notifications.py`: bad review notifications and post-sync `CompetitorStrikeAlert` cluster detection, recorded after a successful sync without failing the `SyncRun`.
  - `app/services/auth.py` and `app/routers/auth.py`: password hashing, bearer tokens, role checks, and admin user management.
  - `app/services/competitors.py` and `app/routers/competitors.py`: market comparison (US-01 competitive set with `CompetitorSelection` pin/dismiss/manual choices, US-02 criteria gap and review-grounded explanation). Scope limits and roadmap: `docs/market-comparison.md`.
  - `app/services/playbook.py`: Gap-to-Win Playbook (LangGraph Dual-RAG, `tone`/`custom_prompt`, `CompetitorPlaybook` cache) and `gpt-image-2.6` social visual generator. Docs: `docs/gap-to-win-playbook.md`.
  - `app/services/price_power.py`: Menu Price-Power Radar (`SAFE_PRICE_RAISE`, `VALUE_LEAK`, `COUNTER_SPECIAL`). Docs: `docs/price-power-and-strike-alerts.md`.
  - `app/services/entitlements.py` and `app/routers/gating.py` / `subscriptions.py`: per-restaurant plans (`FREE`/`PRO`/`BUSINESS`, `RestaurantSubscription`), `require_feature(...)` gates, monthly `UsageRecord` quotas via `metered(...)`. Admin assigns plans; no payments. Docs: `docs/feature-gating.md`.
  - `app/routers/`: Modular route handlers (`auth.py`, `restaurants.py`, `reviews.py`, `competitors.py`, `sync.py`, `notifications.py`, `subscriptions.py`).
  - `seed.py`: Realistic seed data generator.
- **Frontend (`frontend/`)**: React + TypeScript dashboard with role-based login and navigation.

## Coding Conventions

- **Python Version**: 3.12+
- **Type Annotations**: Enforce explicit type hints on all function arguments and return types.
- **Error Handling**: Use `fastapi.HTTPException` with explicit HTTP status codes (`status.HTTP_404_NOT_FOUND`, etc.).
- **Async/Sync**: SQLAlchemy session is synchronous (`SessionLocal`), so route handlers interacting with the DB can be standard `def` functions (FastAPI runs them in threadpools) or handle sessions carefully if async.
- **AI Calling**: Build models only through `app/services/llm.py` (LangChain). Always wrap LLM calls with try/except and fallback to `generate_mock_analysis` so the server never crashes on missing keys or network errors.

## Git & PR Guidelines

- Follow Conventional Commits: `feat(api): ...`, `fix(api): ...`, `docs: ...`, `test: ...`.
- Run tests before any commit: `./api/.venv/bin/python -m unittest discover -s api/tests -v`.
- Never stage `.env` or `*.db` files.
