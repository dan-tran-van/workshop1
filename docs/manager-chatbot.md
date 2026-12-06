# Manager Chatbot (`POST /restaurants/{id}/chat`)

The Manager Chatbot lets restaurant owners, analysts, and admins ask follow-up questions right after reviewing a restaurant's AI analysis and suggestions — without triggering a new paid analysis run.

## User Workflow

1. Open a restaurant on **Overview** or **Insights** and run (or view) its AI review analysis.
2. Review the sentiment summary, 6-aspect breakdown (`food`, `service`, `wait_time`, `hygiene`, `ambience`, `price`), and prioritized improvements.
3. Click **Ask chatbot** to open the assistant dialog (`ManagerChatbot`), pick a starter question chip or type a custom question, and inspect the answer alongside the cited customer reviews.

---

## Architecture

```mermaid
flowchart LR
    UI["Frontend UI<br/>(ManagerChatbot.tsx)"]
    Router["FastAPI Router<br/>POST /restaurants/{id}/chat"]
    Auth["Auth & RBAC<br/>get_current_user + ensure_restaurant_access"]
    ChatSvc["Chat Service<br/>api/app/services/chat.py"]

    subgraph Context["Data & Retrieval"]
        SQL[("SQLite<br/>Restaurant, Review, Analysis")]
        Metrics["analysis.py<br/>calculate_global_review_metrics"]
        Vec["vector_store.py<br/>search_reviews (Pinecone)"]
    end

    subgraph LangChain["llm.py (LangChain layer)"]
        Chain["build_conversational_chain<br/>prompt + history | ChatOpenAI (JSON) | PydanticOutputParser"]
    end

    LLM[("OpenAI / Compatible Gateway")]

    UI -->|"message + history[]"| Router
    Router --> Auth
    Auth --> ChatSvc
    ChatSvc --> SQL
    ChatSvc --> Metrics
    ChatSvc --> Vec
    ChatSvc --> Chain
    Chain --> LLM
```

---

## Request, Retrieval & Fallback Flow

```mermaid
flowchart TD
    Start["POST /restaurants/{id}/chat<br/>Validate ChatRequest (message + <=10 turns history)"] --> Access{"Restaurant exists &<br/>user has access?"}
    Access -- "No" --> Err404["404 Not Found"]
    Access -- "Yes" --> Load["Load reviews + latest cached Analysis<br/>Compute 6-aspect metrics (full scan)"]
    Load --> Semantic{"OPENAI_API_KEY &<br/>Pinecone configured?"}

    Semantic -- "Yes" --> VecQuery["search_reviews(restaurant_ids=[id], limit=6)"]
    VecQuery -- "Semantic hits" --> QuotesSem["retrieval_mode = 'semantic'"]
    VecQuery -- "Empty / error" --> Keyword

    Semantic -- "No" --> Keyword{"Question matches<br/>terms / aspect keywords?"}
    Keyword -- "Yes" --> QuotesKw["Score & sort reviews<br/>retrieval_mode = 'keyword'"]
    Keyword -- "No" --> QuotesRec["Take newest 6 reviews<br/>retrieval_mode = 'recent'"]

    QuotesSem --> KeyCheck
    QuotesKw --> KeyCheck
    QuotesRec --> KeyCheck

    KeyCheck{"OPENAI_API_KEY set?"}
    KeyCheck -- "No" --> Mock["generate_heuristic_answer()<br/>model = 'heuristic-mock'<br/>sources = top 3 quotes"]
    KeyCheck -- "Yes" --> LC["build_conversational_chain(SYSTEM_PROMPT, ChatLLMOutput)<br/>SystemMessage + MessagesPlaceholder(history) + CONTEXT"]
    LC --> Grounding{"Valid JSON & all<br/>cited_review_ids in quotes?"}
    Grounding -- "Yes" --> Reply["Return ChatResponse<br/>(answer + cited sources + model)"]
    Grounding -- "No / provider error" --> Fallback["generate_heuristic_answer()<br/>model = 'heuristic-fallback'<br/>sources = top 3 quotes"]
```

---

## API Reference

### `POST /restaurants/{restaurant_id}/chat`

Answers a manager question grounded in the restaurant's reviews, computed metrics, and latest cached `Analysis`.

#### Authorization
- Requires a valid Bearer JWT (`401 Unauthorized` if missing or invalid).
- `OWNER`: allowed only for assigned restaurants (`404 Not Found` otherwise).
- `ANALYST` and `ADMIN`: allowed for all restaurants.

#### Request Body (`ChatRequest`)

```json
{
  "message": "How can we fix wait time issues this week?",
  "history": [
    { "role": "user", "content": "How are we doing overall?" },
    { "role": "assistant", "content": "Guests love the food, while peak-hour wait times draw 1-star reviews." }
  ]
}
```

| Field | Type | Constraints | Description |
|---|---|---|---|
| `message` | `string` | Required, non-blank, `1..1000` chars | Current manager question (trimmed). |
| `history` | `ChatTurn[]` | Optional, max `20` items (`10` turns) | Prior turns (`role`: `"user"` \| `"assistant"`, `content`: `1..4000` chars). |

#### Response (`200 OK`, `ChatResponse`)

```json
{
  "answer": "Add a dedicated host during weekend rush hours to manage the queue...",
  "sources": [
    {
      "review_id": 12,
      "author_name": "Minh Nguyen",
      "rating": 1.0,
      "text": "We had to wait over an hour, the staff were rude.",
      "published_at": "2024-03-01T12:00:00Z"
    }
  ],
  "analysis_id": 4,
  "retrieval_mode": "semantic",
  "model": "gpt-4o-mini"
}
```

| Field | Type | Description |
|---|---|---|
| `answer` | `string` | Assistant reply (under 180 words in LLM mode; deterministic summary in heuristic mode). |
| `sources` | `ChatSource[]` | Cited customer reviews validated against the retrieved context quotes. |
| `analysis_id` | `int \| null` | ID of the latest cached `Analysis` included in context, or `null` if none exists yet. |
| `retrieval_mode` | `"semantic" \| "keyword" \| "recent"` | Which retrieval stage selected the context quotes. |
| `model` | `string` | Active chat model name, `"heuristic-mock"` (no key), or `"heuristic-fallback"` (provider/validation fallback). |

#### Error Responses
- `401 Unauthorized` — missing or invalid Bearer token.
- `404 Not Found` — restaurant does not exist or is not assigned to the `OWNER`.
- `422 Unprocessable Entity` — blank message, message > 1000 chars, invalid `history` role, or > 20 history items.

---

## Design Choices & Guardrails

1. **Zero extra analysis cost:** Chat reads the latest persisted `Analysis` row (if any) and never calls `get_or_run_restaurant_analysis`. If the analysis is stale (`analysis.review_count != total_reviews`), that flag is passed in context alongside fresh deterministic metrics computed across all reviews.
2. **Stateless conversation history:** The React client (`ManagerChatbot.tsx`) holds the conversation in component state and sends up to the last 10 turns (`20` `ChatTurn` entries) per request. No new database tables are required.
3. **Strict citation grounding:** The LLM must return `cited_review_ids` in JSON mode. `answer_with_llm` verifies every returned ID belongs to the up-to-6 `quotes` provided in the prompt; fabricated or out-of-scope IDs raise `ValueError` and fall back to the deterministic heuristic answer.
4. **Template & prompt-injection safety:** `build_conversational_chain` in `api/app/services/llm.py` uses `SystemMessage` and `MessagesPlaceholder("history")` with `HumanMessage`/`AIMessage` objects so curly braces in prompts or history are never interpreted as template variables, and the system prompt instructs the model to treat review/analysis text strictly as data.
5. **Resilient fallback:** Without `OPENAI_API_KEY` (`heuristic-mock`) or on provider timeout, malformed JSON, or invalid citations (`heuristic-fallback`), `generate_heuristic_answer` answers using `detect_aspects`, the cached analysis breakdown/recommendations/strengths, and the top 3 retrieved reviews.

---

## Testing

Backend unit and integration coverage lives in [api/tests/test_chat.py](../api/tests/test_chat.py) and [api/tests/test_llm.py](../api/tests/test_llm.py):

```bash
# Chat endpoint tests (heuristic mode, LLM citations, fallbacks, validation, RBAC)
./api/.venv/bin/python -m unittest api.tests.test_chat -v

# Full backend test suite
./api/.venv/bin/python -m unittest discover -s api/tests -v

# Frontend TypeScript check & production build
cd frontend && npm run build
```
