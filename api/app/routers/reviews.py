from datetime import datetime
from typing import List, Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Restaurant, Review, User
from app.schemas import (
    ReviewResponse,
    ReviewCreate,
    ReviewSearchResponse,
    ReviewDetectionRequest,
    ReviewDetectionResponse,
)
from app.routers.auth import ensure_restaurant_access, get_current_user, require_roles
from app.services.vector_store import search_reviews
from app.services.review_quality import detect_review

router = APIRouter(tags=["Reviews"])


@router.post("/reviews/detect", response_model=ReviewDetectionResponse)
@router.post("/restaurants/{restaurant_id}/reviews/detect", response_model=ReviewDetectionResponse)
def detect_review_ingestion(
    payload: ReviewDetectionRequest,
    restaurant_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    """On-demand duplicate/spam inspection; does not persist or alter the review."""
    effective_restaurant_id = restaurant_id
    if payload.restaurant_id is not None:
        if effective_restaurant_id is not None and payload.restaurant_id != effective_restaurant_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Body restaurant_id does not match URL path parameter.",
            )
        effective_restaurant_id = payload.restaurant_id

    if effective_restaurant_id is not None:
        restaurant = db.query(Restaurant).filter(Restaurant.id == effective_restaurant_id).first()
        if not restaurant:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restaurant not found")
        ensure_restaurant_access(restaurant, current_user)
    elif current_user.role == "OWNER":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="restaurant_id is required for OWNER detection.",
        )

    result = detect_review(
        db,
        restaurant_id=effective_restaurant_id,
        text=payload.text,
        external_review_id=payload.external_review_id,
    )
    return {
        "decision": result.decision,
        "is_duplicate": result.is_duplicate,
        "is_spam": result.is_spam,
        "confidence": result.confidence,
        "reasons": list(result.reasons),
        "matched_review_id": result.matched_review_id,
    }


@router.get("/reviews/search", response_model=ReviewSearchResponse)
def search_restaurant_reviews(
    q: str = Query(..., min_length=1, description="Search query (semantic or keyword)"),
    restaurant_id: Optional[int] = Query(None, ge=1, description="Optional restaurant ID to scope search"),
    limit: int = Query(10, ge=1, le=100),
    min_similarity: Optional[float] = Query(None, ge=-1.0, le=1.0),
    min_rating: Optional[float] = Query(None, ge=1.0, le=5.0),
    max_rating: Optional[float] = Query(None, ge=1.0, le=5.0),
    source: Optional[Literal["google", "manual"]] = Query(None),
    published_after: Optional[datetime] = Query(None),
    published_before: Optional[datetime] = Query(None),
    aspect: Optional[List[Literal["food", "service", "wait_time", "hygiene", "ambience", "price"]]] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    if not q.strip():
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Query 'q' must not be blank")
    if min_rating is not None and max_rating is not None and min_rating > max_rating:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="min_rating must not exceed max_rating",
        )
    if published_after is not None and published_before is not None and published_after > published_before:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="published_after must not be later than published_before",
        )

    if restaurant_id is not None:
        restaurant = db.query(Restaurant).filter(Restaurant.id == restaurant_id).first()
        if not restaurant:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restaurant not found")
        ensure_restaurant_access(restaurant, current_user)
        scoped_ids: Optional[List[int]] = [restaurant.id]
    elif current_user.role == "OWNER":
        scoped_ids = [owned.id for owned in current_user.restaurants]
    else:
        scoped_ids = None

    return search_reviews(
        db,
        query=q,
        restaurant_ids=scoped_ids,
        limit=limit,
        min_similarity=min_similarity,
        min_rating=min_rating,
        max_rating=max_rating,
        source=source,
        published_after=published_after,
        published_before=published_before,
        aspects=aspect,
    )


@router.get("/restaurants/{restaurant_id}/reviews", response_model=List[ReviewResponse])
def list_restaurant_reviews(
    restaurant_id: int,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    restaurant = db.query(Restaurant).filter(Restaurant.id == restaurant_id).first()
    if not restaurant:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restaurant not found")
    ensure_restaurant_access(restaurant, current_user)

    reviews = (
        db.query(Review)
        .filter(Review.restaurant_id == restaurant_id)
        .order_by(Review.published_at.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    return reviews


@router.post("/restaurants/{restaurant_id}/reviews", response_model=ReviewResponse, status_code=status.HTTP_201_CREATED)
def create_review_for_restaurant(
    restaurant_id: int,
    payload: ReviewCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_roles("ADMIN")),
):
    if payload.restaurant_id is not None and payload.restaurant_id != restaurant_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Body restaurant_id does not match URL path parameter."
        )

    restaurant = db.query(Restaurant).filter(Restaurant.id == restaurant_id).first()
    if not restaurant:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restaurant not found")

    if payload.external_review_id:
        existing = db.query(Review).filter(Review.external_review_id == payload.external_review_id).first()
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Review with external ID '{payload.external_review_id}' already exists."
            )

    detection = detect_review(
        db,
        restaurant_id=restaurant.id,
        text=payload.text,
        external_review_id=payload.external_review_id,
    )
    if detection.decision == "DUPLICATE":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Review is a duplicate of an existing review.",
        )
    if detection.decision == "SPAM":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Review appears to be spam.",
        )

    review_data = payload.model_dump()
    review_data["restaurant_id"] = restaurant_id
    review = Review(**review_data)
    db.add(review)
    db.commit()
    db.refresh(review)
    return review
