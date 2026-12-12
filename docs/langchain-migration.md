# LangChain Migration (OpenAI SDK → LangChain)

All LLM and embedding calls now go through LangChain. Services no longer import the `openai` SDK; they ask one module, `api/app/services/llm.py`, for a model or a ready-made chain. API routes, response schemas, caching, and the heuristic fallbacks did not change.

## What changed

| Call site | Before (OpenAI SDK) | After (LangChain) |
|---|---|---|
| `analysis.py` `analyze_with_llm` (was `analyze_with_openai`) | `client.chat.completions.create(...)` + `json.loads` + `AnalysisResultPayload.model_validate` | `build_structured_chain(system, AnalysisResultPayload)` |
| `competitors.py` `_llm_explanation` | `client.chat.completions.create(...)` + `json.loads` + manual type checks | `build_structured_chain(system, GapExplanationLLMOutput)` + the same review-ID grounding checks |
| `chat.py` `answer_with_llm` | *(New feature)* | `build_conversational_chain(SYSTEM_PROMPT, ChatLLMOutput)` with `MessagesPlaceholder("history")` + review-ID grounding checks |
| `vector_store.py` `embed_texts` | `client.embeddings.create(...)` | `OpenAIEmbeddings.embed_documents(...)` |

`llm.py` exposes:

- `get_chat_model(model, temperature)` → `ChatOpenAI`
- `get_embeddings_model(model)` → `OpenAIEmbeddings` (with `check_embedding_ctx_length=False`, so raw text is sent as before and no tokenizer files are downloaded at runtime)
- `build_structured_chain(system_prompt, schema, model, temperature)` → `prompt | model (JSON mode) | PydanticOutputParser(schema)`
- `build_conversational_chain(system_prompt, schema, model, temperature)` → `prompt (system + history + user_prompt) | model (JSON mode) | PydanticOutputParser(schema)`
- `resolve_chat_model_name(model)` → requested model, else `OPENAI_MODEL`, else `gpt-4o-mini`

### Using an OpenAI-compatible gateway

Set `OPENAI_BASE_URL` to send chat and embedding calls to an OpenAI-compatible endpoint (a course AI portal, a company gateway, a local server) instead of `api.openai.com`. Leave it empty to use OpenAI directly. A gateway key is rejected by `api.openai.com` with `401 Incorrect API key`, so set both together:

```env
OPENAI_API_KEY="<gateway key>"
OPENAI_BASE_URL="https://<gateway-host>/<path>"
OPENAI_MODEL="<model name exactly as the gateway lists it>"
```

If the gateway does not serve embeddings, `embed_texts` returns `[]` and semantic lookups fall back to lexical matching.

## Architecture

```mermaid
flowchart LR
    subgraph Routers["FastAPI routers"]
        R1["POST /restaurants/{id}/analyze"]
        R2["POST /restaurants/{id}/competitors/gap/{aspect}/explain"]
        R3["GET /reviews/search<br/>GET /restaurants/{id}/competitors"]
    end

    subgraph Services["Domain services"]
        A["analysis.py<br/>analyze_with_llm"]
        C["competitors.py<br/>_llm_explanation"]
        V["vector_store.py<br/>embed_texts"]
    end

    subgraph LLM["llm.py (LangChain layer)"]
        CH["build_structured_chain"]
        CM["get_chat_model → ChatOpenAI"]
        EM["get_embeddings_model → OpenAIEmbeddings"]
    end

    OAI[("OpenAI API")]

    R1 --> A
    R2 --> C
    R3 --> V
    A --> CH
    C --> CH
    CH --> CM
    V --> EM
    CM --> OAI
    EM --> OAI
```

## Structured-output chain and fallback

```mermaid
flowchart TD
    Start["Service builds user prompt<br/>(metrics + sampled reviews / facts + quotes)"] --> Key{"OPENAI_API_KEY set?"}
    Key -- no --> Heuristic["Heuristic result<br/>model = heuristic-mock / heuristic"]
    Key -- yes --> Prompt["ChatPromptTemplate<br/>SystemMessage + human {user_prompt}"]
    Prompt --> Model["ChatOpenAI.bind(response_format = json_object)"]
    Model --> Parser["PydanticOutputParser(schema)<br/>strict enums / StrictInt"]
    Parser --> Check{"Valid?<br/>(competitors: evidence IDs<br/>must come from the quotes)"}
    Check -- yes --> Result["Persist / return LLM result<br/>model = gpt-4o-mini"]
    Check -- "no: OutputParserException / ValueError" --> Fallback["Heuristic fallback<br/>model = heuristic-fallback"]
    Model -- "provider error / timeout" --> Fallback
```

Embeddings follow the same rule: with no key, a provider error, or a vector count that does not match the input, `embed_texts` returns `[]` and callers fall back to lexical matching.

## Why `prompt | model | parser` instead of `with_structured_output`

The chain uses JSON mode plus `PydanticOutputParser`. This is what `ChatOpenAI.with_structured_output(schema, method="json_mode")` does internally. Keeping it explicit has two benefits:

- It works with any LangChain chat model that can return JSON, including the fake model used in tests. `with_structured_output` needs provider-specific support.
- Invalid replies raise `OutputParserException`. The existing `except Exception` in each service then turns that into the heuristic fallback, exactly as before.

One small behavior change: a reply wrapped in a Markdown fence (```` ```json ... ``` ````) is now parsed instead of falling back.

## Testing

Tests never reach a provider:

- `tests/support.py` patches `app.services.llm.ChatOpenAI` and `OpenAIEmbeddings` with guards that fail the test if they are called.
- `openai_response(content)` swaps in `RecordingChatModel`, a LangChain chat model that hands every call to a `Mock`. Tests can read the prompts (`completion.call_args.kwargs["messages"]`), count calls, or set `side_effect` to simulate an outage.
- `tests/test_llm.py` covers chain wiring (JSON mode, roles, braces kept as written), markdown-fenced JSON, rejection of invalid or coerced output, error propagation, model factory arguments, and `embed_texts`.

```bash
./api/.venv/bin/python -m unittest discover -s api/tests -v
```

## Next steps this enables

- **Observability**: attach LangChain callbacks (or LangSmith) in `llm.py` to track tokens, latency, and fallback rate per restaurant.
- **Provider swap**: change `get_chat_model` to return another LangChain chat model without touching the services.
- **RAG chatbot / Pinecone**: implemented in `chat.py` (`POST /restaurants/{id}/chat`), reusing `build_conversational_chain` and `vector_store.search_reviews`. See [docs/manager-chatbot.md](manager-chatbot.md).
