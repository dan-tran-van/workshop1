# Review duplicate and spam detection

## Ingestion flow

```mermaid
flowchart TD
    A[Review payload or provider record] --> B[Check external_review_id]
    B -->|Exact match| D[DUPLICATE - reject]
    B -->|No match| C[Normalize text]
    C --> E[Exact normalized match]
    E -->|Match| D
    E -->|No match| F[SequenceMatcher fuzzy scan]
    F -->|Similarity >= 0.92| D
    F -->|Below threshold| G[Weighted heuristic spam score]
    G -->|Score >= 0.65| S[SPAM - reject]
    G -->|Below threshold| H[ACCEPT - persist review]
```

Manual review creation and provider sync both call the same detector before
adding a row. The external-ID check remains a fast exact lookup. Google and mock
sync results count only accepted reviews in `reviews_upserted`.

## On-demand API

Authenticated users can inspect a candidate without writing it:

```http
POST /reviews/detect
Authorization: Bearer <token>
Content-Type: application/json

{
  "restaurant_id": 1,
  "author_name": "Guest",
  "rating": 4.0,
  "text": "Fresh food and friendly service",
  "external_review_id": "candidate-id"
}
```

Owners must scope detection to an assigned restaurant. Admin and Analyst users
may use the global endpoint with an optional restaurant scope. The restaurant
scoped alias is `POST /restaurants/{restaurant_id}/reviews/detect`.

Example response:

```json
{
  "decision": "SPAM",
  "is_duplicate": false,
  "is_spam": true,
  "confidence": 1.0,
  "reasons": ["CONTAINS_LINK", "PROMOTIONAL_LANGUAGE"],
  "matched_review_id": null
}
```

## Algorithm trade-offs

| Approach | Strength | Cost / risk | Where used |
|---|---|---|---|
| External-ID lookup | Lowest false-positive risk; indexed exact query | Misses copied or reformatted reviews | First |
| Normalized exact text | Catches punctuation/case/whitespace variants | Restaurant-scoped scan; misses paraphrases | Ingestion path |
| SequenceMatcher fuzzy scan | Catches small edits and template duplicates | `O(R)` CPU scan; threshold tuning needed | Current MVP |
| Weighted heuristics | Fast, dependency-free spam signals | URLs/promotional words can be valid review text | Fallback with configurable threshold |

This implementation favors low latency and explainability over recall. It adds
no embedding/API cost to ingestion. At roughly 1,000+ reviews per restaurant,
the fuzzy `O(R)` scan should be replaced or bounded by a content hash/cache,
trigram index, or ANN embedding store before high-throughput use.
