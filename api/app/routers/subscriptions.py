from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Restaurant, RestaurantSubscription, User
from app.routers.auth import ensure_restaurant_access, get_current_user, require_roles
from app.schemas import EntitlementsResponse, PlansResponse, SubscriptionResponse, SubscriptionUpdate
from app.services.entitlements import (
    COMPETITOR_LIMITS,
    FEATURE_MIN_PLAN,
    METRIC_FEATURE,
    PLAN_ORDER,
    PLAN_PRICES_USD,
    ROADMAP_FEATURES,
    ROADMAP_PLAN,
    competitor_capacity_used,
    metric_limit,
    period_resets_at,
    plan_has_feature,
    usage_count,
)

router = APIRouter(tags=["Plans & Entitlements"])


def _restaurant_or_404(db: Session, restaurant_id: int) -> Restaurant:
    restaurant = db.query(Restaurant).filter(Restaurant.id == restaurant_id).first()
    if restaurant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restaurant not found")
    return restaurant


def _subscription_response(restaurant: Restaurant) -> SubscriptionResponse:
    sub = restaurant.subscription
    return SubscriptionResponse(
        restaurant_id=restaurant.id,
        plan=restaurant.plan,
        stored_plan=sub.plan if sub else "FREE",
        expires_at=sub.expires_at if sub else None,
        expired=bool(sub and sub.is_expired()),
    )


@router.get("/admin/restaurants/{restaurant_id}/subscription", response_model=SubscriptionResponse)
def get_subscription(
    restaurant_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("ADMIN")),
) -> SubscriptionResponse:
    return _subscription_response(_restaurant_or_404(db, restaurant_id))


@router.put("/admin/restaurants/{restaurant_id}/subscription", response_model=SubscriptionResponse)
def set_subscription(
    restaurant_id: int,
    payload: SubscriptionUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_roles("ADMIN")),
) -> SubscriptionResponse:
    """Stand-in for billing: an administrator assigns the plan directly."""
    restaurant = _restaurant_or_404(db, restaurant_id)
    sub = restaurant.subscription
    if sub is None:
        sub = RestaurantSubscription(restaurant_id=restaurant.id)
        db.add(sub)
    sub.plan = payload.plan
    sub.expires_at = payload.expires_at
    sub.updated_by_user_id = admin.id
    db.commit()
    db.refresh(restaurant)
    return _subscription_response(restaurant)


@router.get("/restaurants/{restaurant_id}/entitlements", response_model=EntitlementsResponse)
def get_entitlements(
    restaurant_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> EntitlementsResponse:
    """What this restaurant's plan unlocks and how much monthly quota is left (for UI gating)."""
    restaurant = _restaurant_or_404(db, restaurant_id)
    ensure_restaurant_access(restaurant, user)
    plan = restaurant.plan
    resets_at = period_resets_at()
    quotas = []
    for metric, feature in METRIC_FEATURE.items():
        limit = metric_limit(plan, metric)
        used = usage_count(db, restaurant.id, metric)
        quotas.append({
            "metric": metric, "feature": feature, "limit": limit, "used": used,
            "remaining": None if limit is None else max(limit - used, 0), "resets_at": resets_at,
        })
    return EntitlementsResponse(
        restaurant_id=restaurant.id,
        plan=plan,
        price_usd_per_month=PLAN_PRICES_USD[plan],
        expires_at=restaurant.subscription.expires_at if restaurant.subscription else None,
        features=[
            {"feature": feature, "enabled": plan_has_feature(plan, feature), "required_plan": min_plan}
            for feature, min_plan in FEATURE_MIN_PLAN.items()
        ],
        quotas=quotas,
        competitors={"limit": COMPETITOR_LIMITS[plan], "used": competitor_capacity_used(db, restaurant.id)},
        roadmap=[{**item, "planned_plan": ROADMAP_PLAN} for item in ROADMAP_FEATURES],
    )


@router.get("/plans", response_model=PlansResponse)
def list_plans() -> PlansResponse:
    """Public plan catalogue (no login) for the landing/pricing page; same config the gates enforce."""
    roadmap = [{**item, "planned_plan": ROADMAP_PLAN} for item in ROADMAP_FEATURES]
    return PlansResponse(
        plans=[
            {
                "plan": plan,
                "price_usd_per_month": PLAN_PRICES_USD[plan],
                "features": [
                    {"feature": feature, "included": plan_has_feature(plan, feature)} for feature in FEATURE_MIN_PLAN
                ],
                "quotas": [
                    {"metric": metric, "feature": feature, "limit": metric_limit(plan, metric)}
                    for metric, feature in METRIC_FEATURE.items()
                ],
                "competitor_limit": COMPETITOR_LIMITS[plan],
            }
            for plan in PLAN_ORDER
        ],
        roadmap=roadmap,
    )
