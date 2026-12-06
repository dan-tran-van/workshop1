# Pinecone Vector Store Architecture

## Data ownership

SQL remains the source of truth for relational and transactional application
data: users and restaurant assignments, restaurants, reviews, cached analyses
and analysis history, sync jobs, competitor selections, and notifications.
Pinecone replaces only the SQL `review_embeddings` table. It contains dense
review vectors and the minimal metadata required for filtering and validating
results:

- `review_id`
- `restaurant_id`
- `model`
- `content_hash`

Review text, names, ratings, and other application records are not copied into
Pinecone metadata. The API hydrates matching IDs from SQL and discards results
whose stored content hash no longer matches the current review.

## Request and indexing flow

```mermaid
flowchart LR
    Client[Web client] --> API[FastAPI]
    API -->|Transactional records| SQL[(SQL database)]
    SQL -->|Canonical reviews and entities| API
    API -->|Review or query text| Embed[OpenAI embeddings]
    Embed -->|Dense vectors| API
    API -->|Upsert vectors and minimal metadata| Pinecone[(Pinecone index)]
    Pinecone -->|Matching review IDs and scores| API
    API -->|Hydrate and validate IDs| SQL
    API -->|Response| Client
```

The Pinecone index must use cosine similarity and have a dimension compatible
with `OPENAI_EMBEDDING_MODEL` (the default `text-embedding-3-small` produces
1536 dimensions). Configure `PINECONE_API_KEY`, `PINECONE_INDEX_NAME`, and
optionally `PINECONE_NAMESPACE`. If Pinecone is not configured, search uses the
existing SQL keyword fallback and competitor ranking uses review-volume
fallbacks. A configured Pinecone service failure is surfaced by the API rather
than silently treated as a successful semantic search.

## Migrating existing SQL vectors

1. Create a Pinecone index with cosine metric and the correct embedding
   dimension. Keep the existing SQL database and take a backup.
2. Set `OPENAI_API_KEY`, `PINECONE_API_KEY`, `PINECONE_INDEX_NAME`, and
   `PINECONE_NAMESPACE`.
3. Run `python backfill_embeddings.py` from `api/`, or
   `docker compose run --rm backfill-embeddings`. The command transfers fresh
   vectors from the legacy SQL `review_embeddings` table first, then embeds
   reviews with missing or stale vectors. It is safe to rerun: vectors are
   keyed by model and review ID and only missing or stale content is re-embedded.
4. Verify vector counts and search results in Pinecone and exercise
   `/reviews/search` and competitor endpoints before removing the legacy table.
   To verify current-review coverage for the configured embedding model and then
   drop the legacy table in the same full backfill run, use
   `python backfill_embeddings.py --drop-sql-table` (or
   `docker compose run --rm backfill-embeddings --drop-sql-table`).

New databases no longer create the SQL `review_embeddings` table. Existing
databases keep their legacy table until an operator removes it after successful
migration and verification; the application no longer reads or writes that
table during normal operation.
