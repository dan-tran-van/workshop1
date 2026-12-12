"""Plan catalogue and monthly usage metering for per-restaurant feature gating.

There is no payment integration: an administrator assigns a plan to a restaurant
(`RestaurantSubscription`). No row, or an expired row, means FREE. This module is the
single place that defines which features and limits each plan has.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import CompetitorSelection, UsageRecord

PLAN_ORDER: tuple[str, ...] = ("FREE", "PRO", "BUSINESS")

# feature -> lowest plan that includes it
FEATURE_MIN_PLAN: dict[str, str] = {
    "analysis": "FREE",
    "competitor_set": "FREE",
    "competitor_gap": "FREE",
    "gap_explain": "PRO",
    "chat": "PRO",
    "competitor_playbook": "PRO",
    "price_power": "PRO",
    "strike_alerts": "PRO",
    "playbook_media": "PRO",
    "tts": "PRO",
}

# Monthly metered actions (those that cost LLM/image calls) and the feature each belongs to.
METRIC_FEATURE: dict[str, str] = {
    "analyses": "analysis",
    "gap_explanations": "gap_explain",
    "chat_messages": "chat",
    "playbook_refreshes": "competitor_playbook",
    "playbook_media": "playbook_media",
}

# plan -> metric -> monthly limit (None = unlimited). Metrics a plan lacks are not available on it.
PLAN_LIMITS: dict[str, dict[str, Optional[int]]] = {
    "FREE": {"analyses": 5},
    "PRO": {"analyses": 300, "gap_explanations": 100, "chat_messages": 500,
            "playbook_refreshes": 30, "playbook_media": 5},
    "BUSINESS": {"analyses": None, "gap_explanations": None, "chat_messages": None,
                 "playbook_refreshes": None, "playbook_media": 3000}  # ~100 / day,
}

# Display-only prices (USD per month). There is no billing: admins assign plans.
PLAN_PRICES_USD: dict[str, int] = {"FREE": 0, "PRO": 49, "BUSINESS": 149}

# Sketched enterprise-grade extras: shown as "coming soon", NOT implemented and NOT gated.
ROADMAP_FEATURES: tuple[dict[str, str], ...] = (
    {"feature": "audit_logging", "title": "Audit logging", "description": "Who did what and when: plan changes, competitor edits, playbook runs"},
    {"feature": "sso_saml", "title": "SSO / SAML", "description": "Company login instead of passwords"},
    {"feature": "api_access", "title": "API keys and access", "description": "Programmatic access to reviews and analyses"},
    {"feature": "custom_roles", "title": "Custom roles", "description": "Permissions beyond OWNER, ANALYST and ADMIN"},
    {"feature": "data_export", "title": "Data export", "description": "CSV or JSON export of reviews, analyses and playbooks"},
    {"feature": "multi_location_rollup", "title": "Multi-location rollup", "description": "One dashboard across all of an owner's restaurants"},
    {"feature": "extended_retention", "title": "Extended data retention", "description": "Longer review and analysis history"},
    {"feature": "priority_support_sla", "title": "Priority support / SLA", "description": "Faster response and an uptime commitment"},
)
ROADMAP_PLAN = "BUSINESS"

# Capacity (not monthly): max pinned/manual competitors per restaurant.
COMPETITOR_LIMITS: dict[str, Optional[int]] = {"FREE": 2, "PRO": 15, "BUSINESS": None}  # None = unlimited


class QuotaExceeded(Exception):
    def __init__(self, metric: str, limit: int, used: int) -> None:
        super().__init__(f"Monthly limit reached for {metric}")
        self.metric, self.limit, self.used = metric, limit, used


def plan_has_feature(plan: str, feature: str) -> bool:
    return PLAN_ORDER.index(plan) >= PLAN_ORDER.index(FEATURE_MIN_PLAN[feature])


def required_plan(feature: str) -> str:
    return FEATURE_MIN_PLAN[feature]


def current_period(now: Optional[datetime] = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m")


def period_resets_at(now: Optional[datetime] = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    year, month = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
    return datetime(year, month, 1, tzinfo=timezone.utc)


def metric_limit(plan: str, metric: str) -> Optional[int]:
    """Monthly limit for a metric on a plan: None = unlimited, 0 = not available."""
    return PLAN_LIMITS[plan].get(metric, 0)


def usage_count(db: Session, restaurant_id: int, metric: str, period: Optional[str] = None) -> int:
    row = (
        db.query(UsageRecord.count)
        .filter(UsageRecord.restaurant_id == restaurant_id, UsageRecord.metric == metric,
                UsageRecord.period == (period or current_period()))
        .first()
    )
    return row[0] if row else 0


def reserve_usage(db: Session, restaurant_id: int, plan: str, metric: str) -> str:
    """Atomically take one unit of a monthly quota, returning the period charged.

    Raises QuotaExceeded when the limit is already reached. Call `release_usage` to give the
    unit back if the action turned out to be free (cache hit) or failed.
    """
    limit = metric_limit(plan, metric)
    period = current_period()
    if limit == 0:
        raise QuotaExceeded(metric, 0, 0)
    for _ in range(2):
        conditions = [UsageRecord.restaurant_id == restaurant_id, UsageRecord.metric == metric,
                      UsageRecord.period == period]
        if limit is not None:
            conditions.append(UsageRecord.count < limit)
        result = db.execute(update(UsageRecord).where(*conditions).values(count=UsageRecord.count + 1))
        if result.rowcount == 1:
            db.commit()
            return period
        db.rollback()
        if usage_count(db, restaurant_id, metric, period) > 0:
            raise QuotaExceeded(metric, limit or 0, usage_count(db, restaurant_id, metric, period))
        try:
            db.add(UsageRecord(restaurant_id=restaurant_id, metric=metric, period=period, count=1))
            db.commit()
            return period
        except IntegrityError:  # concurrent first use created the row; retry the UPDATE
            db.rollback()
    raise QuotaExceeded(metric, limit or 0, usage_count(db, restaurant_id, metric, period))


def release_usage(db: Session, restaurant_id: int, metric: str, period: str) -> None:
    db.execute(
        update(UsageRecord)
        .where(UsageRecord.restaurant_id == restaurant_id, UsageRecord.metric == metric,
               UsageRecord.period == period, UsageRecord.count > 0)
        .values(count=UsageRecord.count - 1)
    )
    db.commit()


def competitor_capacity_used(db: Session, restaurant_id: int) -> int:
    return (
        db.query(CompetitorSelection)
        .filter(CompetitorSelection.restaurant_id == restaurant_id,
                CompetitorSelection.status.in_(("PINNED", "MANUAL")))
        .count()
    )


@dataclass(frozen=True)
class Entitlement:
    restaurant_id: int
    plan: str
