from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import CompetitorSelection, CompetitorStrikeAlert, Restaurant, User
from app.routers.auth import ensure_restaurant_access, require_roles
from app.routers.gating import ensure_competitor_capacity, metered, require_feature
from app.schemas import (
    CompetitiveSetResponse,
    CompetitorCandidate,
    GapExplanationResponse,
    GapTableResponse,
    PlaybookMediaRequest,
    PlaybookRequest,
    PlaybookResponse,
    PricePowerResponse,
    StrikeAlertResponse,
    StrikeAlertStatusRequest,
)
from app.services.entitlements import Entitlement
from app.services.competitors import (
    InsufficientDataError,
    add_competitor,
    build_competitive_set,
    build_gap_table,
    explain_gap,
    list_manual_candidates,
    remove_competitor,
)
from app.services.playbook import PlaybookConfigurationError, generate_playbook, generate_playbook_media
from app.services.price_power import analyze_price_power

router = APIRouter(prefix="/restaurants/{restaurant_id}/competitors", tags=["Market Comparison"])

# Owners use market comparison for their own restaurants; analysts can view any restaurant.
# Only owners change the competitive set. Admins do not use this feature.
view_roles = require_roles("OWNER", "ANALYST")
edit_roles = require_roles("OWNER")


def _restaurant_for(db: Session, restaurant_id: int, user: User) -> Restaurant:
    restaurant = db.query(Restaurant).filter(Restaurant.id == restaurant_id).first()
    if restaurant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restaurant not found")
    ensure_restaurant_access(restaurant, user)
    return restaurant


@router.get("", response_model=CompetitiveSetResponse)
def get_competitive_set(
    restaurant_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(view_roles),
    _gate: Entitlement = Depends(require_feature("competitor_set")),
) -> dict:
    restaurant = _restaurant_for(db, restaurant_id, user)
    return build_competitive_set(db, restaurant, can_edit=user.role == "OWNER")


@router.get("/candidates", response_model=List[CompetitorCandidate])
def get_manual_candidates(
    restaurant_id: int,
    q: Optional[str] = Query(None, description="Search by restaurant name or address"),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(view_roles),
    _gate: Entitlement = Depends(require_feature("competitor_set")),
) -> List[dict]:
    restaurant = _restaurant_for(db, restaurant_id, user)
    return list_manual_candidates(db, restaurant, q.strip() if q else None, limit)


@router.put("/{competitor_id}", response_model=CompetitiveSetResponse)
def select_competitor(
    restaurant_id: int,
    competitor_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(edit_roles),
    gate: Entitlement = Depends(require_feature("competitor_set")),
) -> dict:
    restaurant = _restaurant_for(db, restaurant_id, user)
    competitor = db.query(Restaurant).filter(Restaurant.id == competitor_id).first()
    if competitor is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Competitor restaurant not found")
    already_counted = (
        db.query(CompetitorSelection.id)
        .filter(
            CompetitorSelection.restaurant_id == restaurant.id,
            CompetitorSelection.competitor_id == competitor.id,
            CompetitorSelection.status.in_(("PINNED", "MANUAL")),
        )
        .first()
    )
    if already_counted is None:
        ensure_competitor_capacity(db, gate)
    try:
        add_competitor(db, restaurant, competitor, user.id)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error
    return build_competitive_set(db, restaurant, can_edit=True)


@router.delete("/{competitor_id}", response_model=CompetitiveSetResponse)
def deselect_competitor(
    restaurant_id: int,
    competitor_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(edit_roles),
    _gate: Entitlement = Depends(require_feature("competitor_set")),
) -> dict:
    restaurant = _restaurant_for(db, restaurant_id, user)
    remove_competitor(db, restaurant, competitor_id)
    return build_competitive_set(db, restaurant, can_edit=True)


@router.get("/gap", response_model=GapTableResponse)
def get_gap_table(
    restaurant_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(view_roles),
    _gate: Entitlement = Depends(require_feature("competitor_gap")),
) -> dict:
    restaurant = _restaurant_for(db, restaurant_id, user)
    return build_gap_table(db, restaurant)


@router.post("/gap/{aspect}/explain", response_model=GapExplanationResponse)
def explain_gap_for_criterion(
    restaurant_id: int,
    aspect: str,
    db: Session = Depends(get_db),
    user: User = Depends(view_roles),
    gate: Entitlement = Depends(require_feature("gap_explain")),
) -> dict:
    restaurant = _restaurant_for(db, restaurant_id, user)
    with metered(db, gate, "gap_explanations"):
        try:
            return explain_gap(db, restaurant, aspect)
        except KeyError as error:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown criterion '{aspect}'") from error
        except InsufficientDataError as error:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error


@router.post("/playbook", response_model=PlaybookResponse)
def create_competitor_playbook(
    restaurant_id: int,
    payload: PlaybookRequest = PlaybookRequest(),
    db: Session = Depends(get_db),
    user: User = Depends(view_roles),
    gate: Entitlement = Depends(require_feature("competitor_playbook")),
) -> dict:
    restaurant = _restaurant_for(db, restaurant_id, user)
    # Only uncached generations (cold cache or force_refresh) consume quota; cached reads are refunded.
    with metered(db, gate, "playbook_refreshes") as slot:
        try:
            result = generate_playbook(
                db,
                restaurant,
                window_days=payload.window_days,
                force_refresh=payload.force_refresh,
                tone=payload.tone,
                custom_prompt=payload.custom_prompt,
            )
        except PlaybookConfigurationError as error:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error
        except InsufficientDataError as error:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error
        slot.refund = bool(result.get("cached"))
        return result


@router.post("/playbook/media")
def create_playbook_media(
    restaurant_id: int,
    payload: PlaybookMediaRequest,
    db: Session = Depends(get_db),
    user: User = Depends(view_roles),
    gate: Entitlement = Depends(require_feature("playbook_media")),
) -> Response:
    restaurant = _restaurant_for(db, restaurant_id, user)
    # Every request counts (the in-memory image cache is not observable from the router).
    with metered(db, gate, "playbook_media"):
        try:
            media_bytes, content_type = generate_playbook_media(
                restaurant=restaurant,
                headline=payload.headline,
                overlay_text=payload.overlay_text,
                image_prompt=payload.image_prompt,
                quote_text=payload.quote_text,
                aspect_ratio=payload.aspect_ratio,
                tone=payload.tone,
                custom_prompt=payload.custom_prompt,
            )
        except PlaybookConfigurationError as error:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error
    headers = {"X-Content-Type-Options": "nosniff"}
    if content_type == "image/svg+xml":
        headers["Content-Security-Policy"] = "sandbox"
    return Response(content=media_bytes, media_type=content_type, headers=headers)


@router.get("/price-power", response_model=PricePowerResponse)
def get_price_power_radar(
    restaurant_id: int,
    window_days: int = Query(90, ge=7, le=365),
    db: Session = Depends(get_db),
    user: User = Depends(view_roles),
    _gate: Entitlement = Depends(require_feature("price_power")),
) -> dict:
    restaurant = _restaurant_for(db, restaurant_id, user)
    try:
        return analyze_price_power(db, restaurant, window_days=window_days)
    except PlaybookConfigurationError as error:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error
    except InsufficientDataError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error


@router.get("/strike-alerts", response_model=List[StrikeAlertResponse])
def list_strike_alerts(
    restaurant_id: int,
    status_filter: Optional[str] = Query(None, alias="status"),
    db: Session = Depends(get_db),
    user: User = Depends(view_roles),
    _gate: Entitlement = Depends(require_feature("strike_alerts")),
) -> List[dict]:
    restaurant = _restaurant_for(db, restaurant_id, user)
    query = db.query(CompetitorStrikeAlert).filter(CompetitorStrikeAlert.restaurant_id == restaurant.id)
    if status_filter:
        query = query.filter(CompetitorStrikeAlert.status == status_filter)
    alerts = query.order_by(CompetitorStrikeAlert.created_at.desc(), CompetitorStrikeAlert.id.desc()).all()
    comp_ids = {a.competitor_id for a in alerts}
    comp_names = (
        {r.id: r.name for r in db.query(Restaurant).filter(Restaurant.id.in_(comp_ids)).all()}
        if comp_ids else {}
    )
    return [
        {
            "id": a.id,
            "restaurant_id": a.restaurant_id,
            "competitor_id": a.competitor_id,
            "competitor_name": comp_names.get(a.competitor_id, f"Competitor {a.competitor_id}"),
            "sync_run_id": a.sync_run_id,
            "aspect": a.aspect,
            "cluster_count": a.cluster_count,
            "window_days": a.window_days,
            "summary": a.summary,
            "cited_review_ids": a.cited_review_ids or [],
            "status": a.status,
            "created_at": a.created_at,
        }
        for a in alerts
    ]


@router.patch("/strike-alerts/{alert_id}", response_model=StrikeAlertResponse)
def update_strike_alert_status(
    restaurant_id: int,
    alert_id: int,
    payload: StrikeAlertStatusRequest,
    db: Session = Depends(get_db),
    user: User = Depends(view_roles),
    _gate: Entitlement = Depends(require_feature("strike_alerts")),
) -> dict:
    restaurant = _restaurant_for(db, restaurant_id, user)
    alert = (
        db.query(CompetitorStrikeAlert)
        .filter(CompetitorStrikeAlert.id == alert_id, CompetitorStrikeAlert.restaurant_id == restaurant.id)
        .first()
    )
    if alert is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Strike alert not found")
    alert.status = payload.status
    db.commit()
    db.refresh(alert)
    comp = db.query(Restaurant).filter(Restaurant.id == alert.competitor_id).first()
    return {
        "id": alert.id,
        "restaurant_id": alert.restaurant_id,
        "competitor_id": alert.competitor_id,
        "competitor_name": comp.name if comp else f"Competitor {alert.competitor_id}",
        "sync_run_id": alert.sync_run_id,
        "aspect": alert.aspect,
        "cluster_count": alert.cluster_count,
        "window_days": alert.window_days,
        "summary": alert.summary,
        "cited_review_ids": alert.cited_review_ids or [],
        "status": alert.status,
        "created_at": alert.created_at,
    }
