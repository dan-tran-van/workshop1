"""Pinecone-backed review embeddings and similarity retrieval."""

import hashlib
import json
import logging
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from numbers import Real
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from pinecone import Pinecone
from sqlalchemy import bindparam, inspect, or_, text as sql_text
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Restaurant, Review
from app.services.analysis import ASPECT_ITEMS, ASPECTS_KEYWORDS
from app.services.llm import get_embeddings_model

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SimilarReview:
    review: Review
    similarity: float


@dataclass(frozen=True)
class StoredReviewVector:
    review_id: int
    model: str
    dimensions: int
    content_hash: str


def _validated_vector(vector: Sequence[Real]) -> List[float]:
    if isinstance(vector, (str, bytes)) or not isinstance(vector, Sequence) or not vector:
        raise ValueError("An embedding must be a non-empty numeric sequence")

    normalized: List[float] = []
    for value in vector:
        if isinstance(value, bool) or not isinstance(value, Real):
            raise ValueError("Embedding values must be finite numbers")
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("Embedding values must be finite numbers")
        normalized.append(number)

    if not any(value != 0.0 for value in normalized):
        raise ValueError("An embedding must have a non-zero magnitude")
    return normalized


def _content_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _model_name(model: Optional[str]) -> str:
    model_name = (model or settings.OPENAI_EMBEDDING_MODEL).strip()
    if not model_name:
        raise ValueError("An embedding model name is required")
    return model_name


@lru_cache(maxsize=4)
def _cached_index(api_key: str, index_name: str) -> Any:
    return Pinecone(api_key=api_key).Index(index_name)


def _get_index() -> Any:
    api_key = settings.PINECONE_API_KEY.strip()
    index_name = settings.PINECONE_INDEX_NAME.strip()
    if not api_key or not index_name:
        raise RuntimeError("PINECONE_API_KEY and PINECONE_INDEX_NAME are required for vector operations")
    return _cached_index(api_key, index_name)


def _namespace() -> str:
    return settings.PINECONE_NAMESPACE.strip()


def _vector_id(review_id: int, model: str) -> str:
    return f"{model}:{review_id}"


def _field(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        return value.get(name, default)
    return getattr(value, name, default)


def _matches(response: Any) -> List[Any]:
    return list(_field(response, "matches", []) or [])


def _fetched_vectors(index: Any, ids: Sequence[str], chunk_size: int = 100) -> Dict[str, Any]:
    if not ids:
        return {}
    merged: Dict[str, Any] = {}
    for start in range(0, len(ids), chunk_size):
        chunk = list(ids[start : start + chunk_size])
        response = index.fetch(ids=chunk, namespace=_namespace())
        merged.update(_field(response, "vectors", {}) or {})
    return merged


def _review_source(review: Review) -> str:
    return "google" if (review.external_review_id or "").strip() else "manual"


def _published_timestamp(value: Optional[datetime]) -> int:
    if value is None:
        return 0
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return int(value.timestamp())


def _extract_review_aspects(text: str) -> List[str]:
    lowered = (text or "").lower()
    if not lowered:
        return []
    return [
        aspect
        for aspect, keywords in ASPECT_ITEMS
        if any(keyword in lowered for keyword in keywords)
    ]


def _review_metadata(review: Review, model: str, content_hash: str) -> Dict[str, Any]:
    return {
        "review_id": review.id,
        "restaurant_id": review.restaurant_id,
        "model": model,
        "content_hash": content_hash,
        "rating": float(review.rating),
        "source": _review_source(review),
        "published_at_ts": _published_timestamp(review.published_at),
        "aspects": _extract_review_aspects(review.text),
    }


def _metadata_matches(existing: Mapping[str, Any], expected: Mapping[str, Any]) -> bool:
    return all(_field(existing, key) == value for key, value in expected.items())


def _validate_search_filters(
    min_rating: Optional[float] = None,
    max_rating: Optional[float] = None,
    source: Optional[str] = None,
    published_after: Optional[datetime] = None,
    published_before: Optional[datetime] = None,
    aspects: Optional[Sequence[str]] = None,
) -> Optional[List[str]]:
    for label, rating in (("min_rating", min_rating), ("max_rating", max_rating)):
        if rating is not None:
            if isinstance(rating, bool) or not isinstance(rating, Real) or not math.isfinite(float(rating)):
                raise ValueError(f"{label} must be a finite number")
            if not 1.0 <= float(rating) <= 5.0:
                raise ValueError(f"{label} must be between 1.0 and 5.0")
    if min_rating is not None and max_rating is not None and float(min_rating) > float(max_rating):
        raise ValueError("min_rating must not exceed max_rating")
    if source is not None and source not in ("google", "manual"):
        raise ValueError("source must be 'google' or 'manual'")
    if (
        published_after is not None
        and published_before is not None
        and _published_timestamp(published_after) > _published_timestamp(published_before)
    ):
        raise ValueError("published_after must not be later than published_before")
    if aspects is None:
        return None
    normalized: List[str] = []
    for aspect in aspects:
        key = aspect.strip().lower() if isinstance(aspect, str) else ""
        if key not in ASPECTS_KEYWORDS:
            raise ValueError(f"Unsupported aspect filter: {aspect!r}")
        if key not in normalized:
            normalized.append(key)
    return normalized


def _review_matches_filters(
    review: Review,
    *,
    min_rating: Optional[float] = None,
    max_rating: Optional[float] = None,
    source: Optional[str] = None,
    published_after: Optional[datetime] = None,
    published_before: Optional[datetime] = None,
    aspects: Optional[Sequence[str]] = None,
) -> bool:
    if min_rating is not None and float(review.rating) < float(min_rating):
        return False
    if max_rating is not None and float(review.rating) > float(max_rating):
        return False
    if source is not None and _review_source(review) != source:
        return False
    review_ts = _published_timestamp(review.published_at)
    if published_after is not None and review_ts < _published_timestamp(published_after):
        return False
    if published_before is not None and review_ts > _published_timestamp(published_before):
        return False
    if aspects:
        review_aspects = _extract_review_aspects(review.text)
        if not any(aspect in review_aspects for aspect in aspects):
            return False
    return True


def _upsert(
    index: Any,
    vectors: Sequence[Tuple[Review, str, Sequence[Real], str]],
) -> None:
    if not vectors:
        return
    payload = []
    dimensions = set()
    for review, model, raw_vector, content_hash in vectors:
        vector = _validated_vector(raw_vector)
        dimensions.add(len(vector))
        payload.append({
            "id": _vector_id(review.id, model),
            "values": vector,
            "metadata": _review_metadata(review, model, content_hash),
        })
    if len(dimensions) != 1:
        raise ValueError("All vectors in a Pinecone index must use the same dimensions")
    index.upsert(vectors=payload, namespace=_namespace())


def store_review_embedding(
    db: Session,
    review_id: int,
    embedding: Sequence[Real],
    model: str,
) -> StoredReviewVector:
    """Upsert one review vector to Pinecone; review content remains in SQL."""
    vector = _validated_vector(embedding)
    model_name = _model_name(model)
    review = db.query(Review).filter(Review.id == review_id).first()
    if review is None:
        raise LookupError(f"Review {review_id} does not exist")

    content_hash = _content_hash(review.text)
    _upsert(
        _get_index(),
        [(review, model_name, vector, content_hash)],
    )
    return StoredReviewVector(
        review_id=review.id,
        model=model_name,
        dimensions=len(vector),
        content_hash=content_hash,
    )


def search_similar_reviews(
    db: Session,
    query_embedding: Sequence[Real],
    model: str,
    restaurant_ids: Optional[Sequence[int]] = None,
    limit: int = 10,
    min_similarity: Optional[float] = None,
    min_rating: Optional[float] = None,
    max_rating: Optional[float] = None,
    source: Optional[str] = None,
    published_after: Optional[datetime] = None,
    published_before: Optional[datetime] = None,
    aspects: Optional[Sequence[str]] = None,
) -> List[SimilarReview]:
    """Search Pinecone and hydrate fresh canonical reviews from SQL."""
    query_vector = _validated_vector(query_embedding)
    model_name = _model_name(model)
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("Limit must be a positive integer")
    if min_similarity is not None and (
        isinstance(min_similarity, bool)
        or not isinstance(min_similarity, Real)
        or not math.isfinite(float(min_similarity))
        or not -1.0 <= float(min_similarity) <= 1.0
    ):
        raise ValueError("Minimum similarity must be between -1 and 1")
    normalized_aspects = _validate_search_filters(
        min_rating=min_rating,
        max_rating=max_rating,
        source=source,
        published_after=published_after,
        published_before=published_before,
        aspects=aspects,
    )
    if restaurant_ids is not None and not restaurant_ids:
        return []
    if normalized_aspects is not None and not normalized_aspects:
        return []

    filters: Dict[str, Any] = {"model": {"$eq": model_name}}
    if restaurant_ids is not None:
        filters["restaurant_id"] = {"$in": list(dict.fromkeys(restaurant_ids))}
    if min_rating is not None or max_rating is not None:
        rating_filter: Dict[str, float] = {}
        if min_rating is not None:
            rating_filter["$gte"] = float(min_rating)
        if max_rating is not None:
            rating_filter["$lte"] = float(max_rating)
        filters["rating"] = rating_filter
    if source is not None:
        filters["source"] = {"$eq": source}
    if published_after is not None or published_before is not None:
        ts_filter: Dict[str, int] = {}
        if published_after is not None:
            ts_filter["$gte"] = _published_timestamp(published_after)
        if published_before is not None:
            ts_filter["$lte"] = _published_timestamp(published_before)
        filters["published_at_ts"] = ts_filter
    if normalized_aspects:
        filters["aspects"] = {"$in": normalized_aspects}

    response = _get_index().query(
        vector=query_vector,
        top_k=min(max(limit * 8, limit), 1000),
        filter=filters,
        include_metadata=True,
        include_values=False,
        namespace=_namespace(),
    )
    ranked: List[Tuple[int, int, float, str]] = []
    for match in _matches(response):
        metadata = _field(match, "metadata", {}) or {}
        raw_review_id = _field(metadata, "review_id")
        raw_restaurant_id = _field(metadata, "restaurant_id")
        raw_score = _field(match, "score")
        if raw_review_id is None or raw_restaurant_id is None or raw_score is None:
            logger.warning("Ignoring Pinecone match without review IDs or similarity score")
            continue
        review_id = int(raw_review_id)
        restaurant_id = int(raw_restaurant_id)
        score = float(raw_score)
        if not math.isfinite(score):
            logger.warning("Ignoring Pinecone match with a non-finite similarity score")
            continue
        if min_similarity is not None and score < float(min_similarity):
            continue
        ranked.append((
            review_id,
            restaurant_id,
            max(-1.0, min(1.0, score)),
            str(_field(metadata, "content_hash", "")),
        ))

    if not ranked:
        return []

    review_ids = list(dict.fromkeys(review_id for review_id, _, _, _ in ranked))
    reviews = {
        review.id: review
        for review in db.query(Review).filter(Review.id.in_(review_ids)).all()
    }
    allowed_restaurants = set(restaurant_ids) if restaurant_ids is not None else None
    results: List[SimilarReview] = []
    for review_id, stored_restaurant_id, score, stored_hash in ranked:
        review = reviews.get(review_id)
        if (
            review is None
            or review.restaurant_id != stored_restaurant_id
            or (allowed_restaurants is not None and review.restaurant_id not in allowed_restaurants)
            or stored_hash != _content_hash(review.text)
            or not _review_matches_filters(
                review,
                min_rating=min_rating,
                max_rating=max_rating,
                source=source,
                published_after=published_after,
                published_before=published_before,
                aspects=normalized_aspects,
            )
        ):
            continue
        results.append(SimilarReview(review=review, similarity=score))
        if len(results) >= limit:
            break
    return results


def embed_texts(texts: Sequence[str], model: Optional[str] = None) -> List[List[float]]:
    """Generate embeddings via LangChain; an unset key or provider failure disables semantic search."""
    if not settings.OPENAI_API_KEY or not texts:
        return []
    cleaned = [text.strip() for text in texts]
    if any(not item for item in cleaned):
        raise ValueError("Texts to embed must be non-empty")

    model_name = _model_name(model)
    try:
        vectors = [_validated_vector(vector) for vector in get_embeddings_model(model_name).embed_documents(cleaned)]
        if len(vectors) != len(cleaned):
            raise ValueError("Embedding provider returned an unexpected number of vectors")
        return vectors
    except Exception as exc:
        logger.warning("Embedding generation failed for model '%s': %s", model_name, exc)
        return []


def _index_reviews(
    db: Session,
    reviews: Sequence[Review],
    model: Optional[str] = None,
    batch_size: int = 100,
) -> int:
    """Index reviews missing a current vector in Pinecone."""
    if not settings.OPENAI_API_KEY or not reviews:
        return 0
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
        raise ValueError("Batch size must be a positive integer")

    model_name = _model_name(model)
    index = _get_index()
    review_ids = [review.id for review in reviews]
    existing: Dict[int, Any] = {}
    for start in range(0, len(review_ids), 1000):
        chunk_ids = review_ids[start : start + 1000]
        fetched = _fetched_vectors(index, [_vector_id(review_id, model_name) for review_id in chunk_ids])
        for review_id in chunk_ids:
            vector = fetched.get(_vector_id(review_id, model_name))
            if vector is not None:
                existing[review_id] = vector

    pending = [
        review
        for review in reviews
        if review.text.strip() and not _metadata_matches(
            _field(existing.get(review.id), "metadata", {}) or {},
            _review_metadata(review, model_name, _content_hash(review.text)),
        )
    ]
    stored_count = 0
    for start in range(0, len(pending), batch_size):
        chunk = pending[start : start + batch_size]
        vectors = embed_texts([review.text for review in chunk], model=model_name)
        if len(vectors) != len(chunk):
            raise RuntimeError("Embedding generation did not return one vector per review")
        _upsert(index, [
            (review, model_name, vector, _content_hash(review.text))
            for review, vector in zip(chunk, vectors)
        ])
        stored_count += len(chunk)
    return stored_count


def ensure_review_embeddings(
    db: Session,
    review_ids: Sequence[int],
    model: Optional[str] = None,
    batch_size: int = 100,
) -> int:
    """Index missing or stale vectors for the requested reviews when configured."""
    if not settings.OPENAI_API_KEY or not review_ids:
        return 0
    reviews = (
        db.query(Review)
        .filter(Review.id.in_(list(dict.fromkeys(review_ids))))
        .order_by(Review.id.asc())
        .all()
    )
    return _index_reviews(db, reviews, model=model, batch_size=batch_size)


def ensure_restaurant_embeddings(
    db: Session,
    restaurant_ids: Sequence[int],
    model: Optional[str] = None,
    batch_size: int = 100,
) -> int:
    """Index missing or stale vectors for the requested restaurants when configured."""
    if not settings.OPENAI_API_KEY or not restaurant_ids:
        return 0
    reviews = (
        db.query(Review)
        .filter(Review.restaurant_id.in_(list(dict.fromkeys(restaurant_ids))))
        .order_by(Review.id.asc())
        .all()
    )
    return _index_reviews(db, reviews, model=model, batch_size=batch_size)


def rank_restaurants_by_embedding_similarity(
    db: Session,
    source_restaurant_id: int,
    candidate_ids: Sequence[int],
    model: Optional[str] = None,
) -> Dict[int, float]:
    """Rank candidates by mean best-match cosine similarity to source reviews."""
    unique_candidates = [cid for cid in dict.fromkeys(candidate_ids) if cid != source_restaurant_id]
    if (
        not unique_candidates
        or not settings.PINECONE_API_KEY.strip()
        or not settings.PINECONE_INDEX_NAME.strip()
    ):
        return {}

    model_name = _model_name(model)
    source_reviews = (
        db.query(Review)
        .filter(Review.restaurant_id == source_restaurant_id)
        .order_by(Review.id.asc())
        .all()
    )
    if not source_reviews:
        return {}

    index = _get_index()
    fetched = _fetched_vectors(
        index,
        [_vector_id(review.id, model_name) for review in source_reviews],
    )
    source_vectors: List[List[float]] = []
    for review in source_reviews:
        record = fetched.get(_vector_id(review.id, model_name))
        metadata = _field(record, "metadata", {}) or {}
        if record is None or _field(metadata, "content_hash") != _content_hash(review.text):
            continue
        source_vectors.append(_validated_vector(_field(record, "values", [])))
    if not source_vectors:
        return {}

    score_totals: Dict[int, float] = {candidate_id: 0.0 for candidate_id in unique_candidates}
    matched_candidates = set()
    for vector in source_vectors:
        response = index.query(
            vector=vector,
            top_k=1000,
            filter={
                "model": {"$eq": model_name},
                "restaurant_id": {"$in": unique_candidates},
            },
            include_metadata=True,
            include_values=False,
            namespace=_namespace(),
        )
        matches_by_review: Dict[int, Tuple[int, float, str]] = {}
        for match in _matches(response):
            metadata = _field(match, "metadata", {}) or {}
            review_id = _field(metadata, "review_id")
            restaurant_id = _field(metadata, "restaurant_id")
            score = _field(match, "score")
            if review_id is None or restaurant_id is None or score is None:
                continue
            numeric_score = float(score)
            if not math.isfinite(numeric_score):
                continue
            matches_by_review[int(review_id)] = (
                int(restaurant_id),
                numeric_score,
                str(_field(metadata, "content_hash", "")),
            )

        if not matches_by_review:
            continue
        candidate_reviews = {
            review.id: review
            for review in db.query(Review)
            .filter(Review.id.in_(list(matches_by_review)))
            .all()
        }
        best_by_restaurant: Dict[int, float] = {}
        for review_id, (restaurant_id, score, stored_hash) in matches_by_review.items():
            review = candidate_reviews.get(review_id)
            if (
                review is None
                or review.restaurant_id != restaurant_id
                or restaurant_id not in score_totals
                or stored_hash != _content_hash(review.text)
            ):
                continue
            best_by_restaurant[restaurant_id] = max(
                best_by_restaurant.get(restaurant_id, -1.0),
                score,
            )
        for candidate_id, score in best_by_restaurant.items():
            score_totals[candidate_id] += score
            matched_candidates.add(candidate_id)

    return {
        candidate_id: max(-1.0, min(1.0, total / len(source_vectors)))
        for candidate_id, total in score_totals.items()
        if candidate_id in matched_candidates
    }


def search_reviews(
    db: Session,
    query: str,
    restaurant_ids: Optional[Sequence[int]] = None,
    limit: int = 10,
    min_similarity: Optional[float] = None,
    model: Optional[str] = None,
    min_rating: Optional[float] = None,
    max_rating: Optional[float] = None,
    source: Optional[str] = None,
    published_after: Optional[datetime] = None,
    published_before: Optional[datetime] = None,
    aspects: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Search Pinecone when configured, otherwise use SQL keyword matching."""
    cleaned = query.strip()
    if not cleaned:
        raise ValueError("Search query must be non-empty")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("Limit must be a positive integer")
    normalized_aspects = _validate_search_filters(
        min_rating=min_rating,
        max_rating=max_rating,
        source=source,
        published_after=published_after,
        published_before=published_before,
        aspects=aspects,
    )
    if restaurant_ids is not None and not restaurant_ids:
        return {"query": cleaned, "mode": "semantic", "model": None, "results": []}
    if normalized_aspects is not None and not normalized_aspects:
        return {"query": cleaned, "mode": "semantic", "model": None, "results": []}

    model_name = _model_name(model)
    if settings.PINECONE_API_KEY.strip() and settings.PINECONE_INDEX_NAME.strip():
        query_vectors = embed_texts([cleaned], model=model_name)
        if query_vectors:
            matches = search_similar_reviews(
                db,
                query_vectors[0],
                model=model_name,
                restaurant_ids=restaurant_ids,
                limit=limit,
                min_similarity=min_similarity,
                min_rating=min_rating,
                max_rating=max_rating,
                source=source,
                published_after=published_after,
                published_before=published_before,
                aspects=normalized_aspects,
            )
            restaurant_names = {
                row.id: row.name
                for row in db.query(Restaurant.id, Restaurant.name)
                .filter(Restaurant.id.in_([match.review.restaurant_id for match in matches]))
                .all()
            } if matches else {}
            if matches:
                return {
                    "query": cleaned,
                    "mode": "semantic",
                    "model": model_name,
                    "results": [
                        {
                            "id": match.review.id,
                            "restaurant_id": match.review.restaurant_id,
                            "restaurant_name": restaurant_names.get(match.review.restaurant_id, ""),
                            "author_name": match.review.author_name,
                            "author_uri": match.review.author_uri,
                            "rating": match.review.rating,
                            "text": match.review.text,
                            "published_at": match.review.published_at,
                            "external_review_id": match.review.external_review_id,
                            "similarity": round(match.similarity, 4),
                            "match_type": "semantic",
                        }
                        for match in matches
                    ],
                }

    keyword_query = (
        db.query(Review, Restaurant.name)
        .join(Restaurant, Restaurant.id == Review.restaurant_id)
        .filter(Review.text.ilike(f"%{cleaned}%"))
    )
    if restaurant_ids is not None:
        keyword_query = keyword_query.filter(Review.restaurant_id.in_(restaurant_ids))
    if min_rating is not None:
        keyword_query = keyword_query.filter(Review.rating >= float(min_rating))
    if max_rating is not None:
        keyword_query = keyword_query.filter(Review.rating <= float(max_rating))
    if source == "google":
        keyword_query = keyword_query.filter(
            Review.external_review_id.isnot(None),
            Review.external_review_id != "",
        )
    elif source == "manual":
        keyword_query = keyword_query.filter(
            or_(Review.external_review_id.is_(None), Review.external_review_id == "")
        )
    if published_after is not None:
        keyword_query = keyword_query.filter(
            Review.published_at >= datetime.fromtimestamp(_published_timestamp(published_after), tz=timezone.utc)
        )
    if published_before is not None:
        keyword_query = keyword_query.filter(
            Review.published_at <= datetime.fromtimestamp(_published_timestamp(published_before), tz=timezone.utc)
        )
    if normalized_aspects:
        aspect_keywords = tuple(
            kw for aspect in normalized_aspects for kw in ASPECTS_KEYWORDS[aspect]
        )
        keyword_query = keyword_query.filter(
            or_(*(Review.text.ilike(f"%{kw}%") for kw in aspect_keywords))
        )
    rows = keyword_query.order_by(Review.published_at.desc(), Review.id.desc()).limit(limit).all()

    return {
        "query": cleaned,
        "mode": "keyword_fallback",
        "model": None,
        "results": [
            {
                "id": review.id,
                "restaurant_id": review.restaurant_id,
                "restaurant_name": restaurant_name,
                "author_name": review.author_name,
                "author_uri": review.author_uri,
                "rating": review.rating,
                "text": review.text,
                "published_at": review.published_at,
                "external_review_id": review.external_review_id,
                "similarity": None,
                "match_type": "keyword",
            }
            for review, restaurant_name in rows
        ],
    }


def migrate_legacy_sql_embeddings(
    db: Session,
    review_ids: Optional[Sequence[int]] = None,
    model: Optional[str] = None,
    batch_size: int = 100,
) -> int:
    """Copy current vectors from the legacy SQL table to Pinecone without re-embedding."""
    if not inspect(db.get_bind()).has_table("review_embeddings"):
        return 0
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
        raise ValueError("Batch size must be a positive integer")

    index = _get_index()
    statement = sql_text(
        "SELECT review_id, model, embedding, content_hash FROM review_embeddings"
    )
    if review_ids is not None:
        ids = list(dict.fromkeys(review_ids))
        if not ids:
            return 0
        statement = sql_text(
            "SELECT review_id, model, embedding, content_hash "
            "FROM review_embeddings WHERE review_id IN :review_ids"
        ).bindparams(bindparam("review_ids", expanding=True))
        rows = db.execute(statement, {"review_ids": ids}).all()
    else:
        rows = db.execute(statement).all()

    transferred = 0
    for start in range(0, len(rows), batch_size):
        chunk = rows[start : start + batch_size]
        if model is not None:
            chunk = [row for row in chunk if row.model == model]
        if not chunk:
            continue
        fetched = _fetched_vectors(
            index,
            [_vector_id(row.review_id, row.model) for row in chunk],
        )
        current_reviews = {
            review.id: review
            for review in db.query(Review)
            .filter(Review.id.in_([row.review_id for row in chunk]))
            .all()
        }
        vectors: List[Tuple[Review, str, Sequence[Real], str]] = []
        for row in chunk:
            review = current_reviews.get(row.review_id)
            if review is None or row.content_hash != _content_hash(review.text):
                continue
            old_vector = fetched.get(_vector_id(row.review_id, row.model))
            old_metadata = _field(old_vector, "metadata", {}) or {}
            if _metadata_matches(
                old_metadata,
                _review_metadata(review, row.model, row.content_hash),
            ):
                continue
            raw_embedding = row.embedding
            if isinstance(raw_embedding, (str, bytes)):
                raw_embedding = json.loads(raw_embedding)
            vectors.append((
                review,
                row.model,
                _validated_vector(raw_embedding),
                row.content_hash,
            ))
        for vector_start in range(0, len(vectors), batch_size):
            vector_chunk = vectors[vector_start : vector_start + batch_size]
            _upsert(index, vector_chunk)
            transferred += len(vector_chunk)
    return transferred


def drop_legacy_sql_embedding_table(db: Session, model: Optional[str] = None) -> bool:
    """Drop the legacy SQL vector table only after Pinecone coverage is verified."""
    if not inspect(db.get_bind()).has_table("review_embeddings"):
        return False

    model_name = _model_name(model)
    reviews = (
        db.query(Review)
        .order_by(Review.id.asc())
        .all()
    )
    index = _get_index()
    missing_ids: List[int] = []
    for start in range(0, len(reviews), 1000):
        chunk = reviews[start : start + 1000]
        fetched = _fetched_vectors(
            index,
            [
                _vector_id(review.id, model_name)
                for review in chunk
                if review.text.strip()
            ],
        )
        for review in chunk:
            if not review.text.strip():
                continue
            vector = fetched.get(_vector_id(review.id, model_name))
            metadata = _field(vector, "metadata", {}) or {}
            if (
                _field(metadata, "content_hash") != _content_hash(review.text)
                or _field(metadata, "restaurant_id") != review.restaurant_id
            ):
                missing_ids.append(review.id)

    if missing_ids:
        raise RuntimeError(
            f"Cannot drop review_embeddings: {len(missing_ids)} current review vector(s) "
            "are missing or stale in Pinecone. Run a full backfill and retry."
        )

    db.execute(sql_text("DROP TABLE review_embeddings"))
    db.commit()
    return True
