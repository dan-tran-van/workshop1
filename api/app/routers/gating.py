"""FastAPI dependencies for per-restaurant feature gating and quota metering."""

from contextlib import contextmanager
from typing import Callable, Iterator

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Restaurant, User
from app.routers.auth import ensure_restaurant_access, get_current_user
from app.services.entitlements import (
    COMPETITOR_LIMITS,
    METRIC_FEATURE,
    Entitlement,
    QuotaExceeded,
    competitor_capacity_used,
    period_resets_at,
    plan_has_feature,
    release_usage,
    required_plan,
    reserve_usage,
)


def require_feature(feature: str) -> Callable[..., Entitlement]:
    """Dependency for routes under `/restaurants/{restaurant_id}/...`.

    Declare it AFTER the role dependency so role checks answer first. Missing or foreign
    restaurants still return 404; a restaurant whose plan lacks the feature returns 403
    with a machine-readable `FEATURE_NOT_IN_PLAN` detail.
    """

    def dependency(
        restaurant_id: int,
        db: Session = Depends(get_db),
        user: User = Depends(get_current_user),
    ) -> Entitlement:
        restaurant = db.query(Restaurant).filter(Restaurant.id == restaurant_id).first()
        if restaurant is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restaurant not found")
        ensure_restaurant_access(restaurant, user)
        plan = restaurant.plan
        if not plan_has_feature(plan, feature):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "FEATURE_NOT_IN_PLAN",
                    "feature": feature,
                    "current_plan": plan,
                    "required_plan": required_plan(feature),
                    "message": f"This feature requires the {required_plan(feature)} plan.",
                },
            )
        return Entitlement(restaurant_id=restaurant.id, plan=plan)

    return dependency


class Reservation:
    """Set `refund = True` inside a `metered` block when the action turned out to be free."""

    def __init__(self) -> None:
        self.refund = False


@contextmanager
def metered(db: Session, entitlement: Entitlement, metric: str) -> Iterator[Reservation]:
    """Reserve one unit of a monthly quota; give it back on failure or when `refund` is set.

    Raises 429 `QUOTA_EXCEEDED` (or 403 if the plan has no allowance for the metric at all).
    """
    try:
        period = reserve_usage(db, entitlement.restaurant_id, entitlement.plan, metric)
    except QuotaExceeded as error:
        if error.limit == 0:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "FEATURE_NOT_IN_PLAN", "feature": METRIC_FEATURE[metric],
                        "current_plan": entitlement.plan, "required_plan": required_plan(METRIC_FEATURE[metric])},
            ) from error
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "QUOTA_EXCEEDED", "metric": metric, "limit": error.limit, "used": error.used,
                    "plan": entitlement.plan, "resets_at": period_resets_at().isoformat()},
        ) from error
    reservation = Reservation()
    try:
        yield reservation
    except BaseException:
        release_usage(db, entitlement.restaurant_id, metric, period)
        raise
    if reservation.refund:
        release_usage(db, entitlement.restaurant_id, metric, period)


def ensure_competitor_capacity(db: Session, entitlement: Entitlement) -> None:
    """Block adding another pinned/manual competitor beyond the plan's capacity."""
    limit = COMPETITOR_LIMITS[entitlement.plan]
    if limit is None:
        return
    used = competitor_capacity_used(db, entitlement.restaurant_id)
    if used >= limit:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "COMPETITOR_LIMIT_REACHED", "limit": limit, "used": used,
                    "plan": entitlement.plan,
                    "message": f"The {entitlement.plan} plan allows up to {limit} pinned or manual competitors."},
        )
