import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Sequence

from sqlalchemy.orm import Session

from app.config import settings
from app.models import CompetitorSelection, CompetitorStrikeAlert, Notification, Restaurant, Review
from app.services.analysis import ASPECTS_KEYWORDS

logger = logging.getLogger(__name__)

IN_APP_CHANNEL = "in_app"


def is_bad_review(review: Review) -> bool:
    return review.rating <= settings.BAD_REVIEW_RATING_THRESHOLD


def notify_bad_reviews(db: Session, reviews: List[Review], sync_run_id: Optional[int] = None) -> List[Notification]:
    """
    Record an in-app notification for each newly synced review at or below the rating threshold.
    Failures are logged and never propagate, so a completed sync is never turned into an error.
    """
    if not settings.BAD_REVIEW_NOTIFICATIONS_ENABLED:
        return []

    bad_reviews = [review for review in reviews if is_bad_review(review)]
    if not bad_reviews:
        return []

    try:
        now = datetime.now(timezone.utc)
        notifications: List[Notification] = []
        for review in bad_reviews:
            already_notified = (
                db.query(Notification)
                .filter(Notification.review_id == review.id, Notification.channel == IN_APP_CHANNEL)
                .first()
            )
            if already_notified:
                continue
            notification = Notification(
                restaurant_id=review.restaurant_id,
                review_id=review.id,
                sync_run_id=sync_run_id,
                channel=IN_APP_CHANNEL,
                status="SENT",
                sent_at=now
            )
            db.add(notification)
            notifications.append(notification)
        db.commit()
    except Exception:
        logger.exception("Failed to record bad review notifications")
        db.rollback()
        return []

    for notification in notifications:
        logger.warning(
            "Bad review alert: restaurant_id=%s review_id=%s rating=%s",
            notification.restaurant_id, notification.review_id, notification.review.rating
        )
    return notifications


def detect_and_record_strike_alerts(
    db: Session,
    reviews: Sequence[Review],
    sync_run_id: Optional[int] = None,
    window_days: int = 7,
    min_cluster_count: int = 3,
) -> List[CompetitorStrikeAlert]:
    """Detect clusters of low-rated competitor reviews after sync and record CompetitorStrikeAlerts.

    Failures are logged and rolled back, never propagating to fail a completed SyncRun.
    """
    low_reviews = [r for r in reviews if r.rating <= 3.0]
    if not low_reviews:
        return []

    updated_competitor_ids = sorted({r.restaurant_id for r in low_reviews})
    try:
        selections = (
            db.query(CompetitorSelection)
            .filter(
                CompetitorSelection.competitor_id.in_(updated_competitor_ids),
                CompetitorSelection.status.in_(("PINNED", "MANUAL")),
            )
            .all()
        )
        if not selections:
            return []

        since = datetime.now(timezone.utc) - timedelta(days=window_days)
        recent_low = (
            db.query(Review)
            .filter(
                Review.restaurant_id.in_(updated_competitor_ids),
                Review.rating <= 3.0,
                Review.published_at >= since,
            )
            .order_by(Review.published_at.desc(), Review.id.desc())
            .all()
        )
        comp_names: Dict[int, str] = {
            r.id: r.name
            for r in db.query(Restaurant).filter(Restaurant.id.in_(updated_competitor_ids)).all()
        }

        # Precompute aspect clusters once per updated competitor to avoid redundant scans across owners.
        clusters_by_comp: Dict[int, Dict[str, List[Review]]] = {}
        for comp_id in updated_competitor_ids:
            comp_reviews = [r for r in recent_low if r.restaurant_id == comp_id]
            comp_clusters: Dict[str, List[Review]] = {}
            for aspect, keywords in ASPECTS_KEYWORDS.items():
                matched = [r for r in comp_reviews if any(kw in r.text.lower() for kw in keywords)]
                if len(matched) >= min_cluster_count:
                    comp_clusters[aspect] = matched
            if comp_clusters:
                clusters_by_comp[comp_id] = comp_clusters

        alerts: List[CompetitorStrikeAlert] = []
        for sel in selections:
            for aspect, matched in clusters_by_comp.get(sel.competitor_id, {}).items():
                existing = (
                    db.query(CompetitorStrikeAlert)
                    .filter(
                        CompetitorStrikeAlert.restaurant_id == sel.restaurant_id,
                        CompetitorStrikeAlert.competitor_id == sel.competitor_id,
                        CompetitorStrikeAlert.aspect == aspect,
                        CompetitorStrikeAlert.status == "UNREAD",
                        CompetitorStrikeAlert.created_at >= since,
                    )
                    .first()
                )
                if existing is not None:
                    continue
                comp_name = comp_names.get(sel.competitor_id, f"Competitor {sel.competitor_id}")
                label = aspect.replace("_", " ")
                alert = CompetitorStrikeAlert(
                    restaurant_id=sel.restaurant_id,
                    competitor_id=sel.competitor_id,
                    sync_run_id=sync_run_id,
                    aspect=aspect,
                    cluster_count=len(matched),
                    window_days=window_days,
                    summary=f"{comp_name} received {len(matched)} low-rated {label} reviews in the last {window_days} days.",
                    cited_review_ids=[r.id for r in matched[:5]],
                    status="UNREAD",
                )
                db.add(alert)
                alerts.append(alert)
        db.commit()
        return alerts
    except Exception:
        logger.exception("Failed to detect/record competitor strike alerts")
        db.rollback()
        return []
