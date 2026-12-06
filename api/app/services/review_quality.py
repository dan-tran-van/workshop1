import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Optional, Sequence

from sqlalchemy.orm import Session

from app.config import settings
from app.models import Review


@dataclass(frozen=True)
class ReviewDetectionResult:
    decision: str
    is_duplicate: bool
    is_spam: bool
    confidence: float
    reasons: tuple[str, ...]
    matched_review_id: Optional[int] = None


def normalize_review_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text or "").lower()
    normalized = normalized.replace("_", " ")
    return " ".join(re.sub(r"[^\w\s]", " ", normalized, flags=re.UNICODE).split())


def _spam_score(text: str) -> tuple[float, list[str]]:
    cleaned = (text or "").strip()
    normalized = normalize_review_text(cleaned)
    words = normalized.split()
    score = 0.0
    reasons: list[str] = []

    if len(normalized) < 8:
        score += 0.35
        reasons.append("TEXT_TOO_SHORT")
    if re.search(r"https?://|www\.|wa\.me|t\.me", cleaned, re.IGNORECASE):
        score += 0.45
        reasons.append("CONTAINS_LINK")
    if re.search(r"\b(call|contact|telegram|whatsapp|discount|promo|promotion|free|click|join|buy now|dm me)\b", cleaned, re.IGNORECASE):
        score += 0.35
        reasons.append("PROMOTIONAL_LANGUAGE")
    if cleaned and sum(1 for char in cleaned if char.isupper()) / len(cleaned) > 0.75:
        score += 0.25
        reasons.append("EXCESSIVE_CAPITALS")
    if re.search(r"([!?.,])\1{3,}", cleaned):
        score += 0.20
        reasons.append("EXCESSIVE_PUNCTUATION")
    if len(words) >= 3:
        unique_ratio = len(set(words)) / len(words)
        if unique_ratio < 0.35:
            score += 0.35
            reasons.append("REPETITIVE_TEXT")

    digit_ratio = sum(char.isdigit() for char in cleaned) / max(len(cleaned), 1)
    if digit_ratio > 0.25:
        score += 0.25
        reasons.append("PHONE_OR_NUMBER_SPAM")

    return min(score, 1.0), reasons


def detect_review(
    db: Session,
    *,
    restaurant_id: Optional[int],
    text: str,
    external_review_id: Optional[str] = None,
) -> ReviewDetectionResult:
    """Detect duplicate identity/content and heuristic spam before ingestion."""
    if external_review_id:
        exact = db.query(Review).filter(Review.external_review_id == external_review_id).first()
        if exact:
            return ReviewDetectionResult(
                "DUPLICATE", True, False, 1.0,
                ("EXTERNAL_ID_DUPLICATE",), exact.id,
            )

    normalized = normalize_review_text(text)
    if normalized:
        query = db.query(Review)
        if restaurant_id is not None:
            query = query.filter(Review.restaurant_id == restaurant_id)

        existing_reviews: Sequence[Review] = query.all()
        exact_match = next(
            (review for review in existing_reviews if normalize_review_text(review.text) == normalized),
            None,
        )
        if exact_match:
            return ReviewDetectionResult(
                "DUPLICATE", True, False, 1.0,
                ("NORMALIZED_TEXT_DUPLICATE",), exact_match.id,
            )

        threshold = float(settings.REVIEW_DUPLICATE_SIMILARITY_THRESHOLD)
        best: Optional[tuple[Review, float]] = None
        for review in existing_reviews:
            candidate = normalize_review_text(review.text)
            if not candidate:
                continue
            similarity = SequenceMatcher(None, normalized.split(), candidate.split()).ratio()
            if best is None or similarity > best[1]:
                best = (review, similarity)
        if best and best[1] >= threshold:
            return ReviewDetectionResult(
                "DUPLICATE", True, False, round(best[1], 4),
                ("FUZZY_TEXT_DUPLICATE",), best[0].id,
            )

    spam_score, spam_reasons = _spam_score(text)
    if spam_score >= float(settings.REVIEW_SPAM_SCORE_THRESHOLD):
        return ReviewDetectionResult(
            "SPAM", False, True, round(spam_score, 4),
            tuple(spam_reasons),
        )

    return ReviewDetectionResult("ACCEPT", False, False, round(1.0 - spam_score, 4), ())
