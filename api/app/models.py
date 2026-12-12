
from datetime import datetime, timezone

from sqlalchemy import Column, Integer, String, Float, Text, Boolean, DateTime, ForeignKey, JSON, Table, UniqueConstraint

from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database import Base


user_restaurants = Table(
    "user_restaurants",
    Base.metadata,
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("restaurant_id", Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), primary_key=True),
)


class Restaurant(Base):
    __tablename__ = "restaurants"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    google_place_id = Column(String(255), unique=True, index=True, nullable=False)
    name = Column(String(255), nullable=False, index=True)
    address = Column(String(500), nullable=True)
    google_rating = Column(Float, nullable=True)
    user_rating_count = Column(Integer, nullable=True)
    last_synced_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    # Relationships
    reviews = relationship("Review", back_populates="restaurant", cascade="all, delete-orphan", order_by="desc(Review.published_at)")
    analyses = relationship("Analysis", back_populates="restaurant", cascade="all, delete-orphan", order_by="desc(Analysis.created_at)")
    owners = relationship("User", secondary=user_restaurants, back_populates="restaurants")
    subscription = relationship("RestaurantSubscription", back_populates="restaurant", uselist=False, cascade="all, delete-orphan")

    @property
    def plan(self) -> str:
        """Effective plan: FREE when there is no subscription row or it has expired."""
        sub = self.subscription
        if sub is None or sub.is_expired():
            return "FREE"
        return sub.plan


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    email = Column(String(320), unique=True, index=True, nullable=False)
    full_name = Column(String(255), nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(30), nullable=False, default="OWNER")
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    restaurants = relationship("Restaurant", secondary=user_restaurants, back_populates="owners")


class Review(Base):
    __tablename__ = "reviews"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    restaurant_id = Column(Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True)
    external_review_id = Column(String(255), unique=True, index=True, nullable=True)
    author_name = Column(String(255), nullable=False)
    author_uri = Column(String(500), nullable=True)
    rating = Column(Float, nullable=False)
    text = Column(Text, nullable=False)
    published_at = Column(DateTime(timezone=True), nullable=False)

    # Relationships
    restaurant = relationship("Restaurant", back_populates="reviews")
class Analysis(Base):
    __tablename__ = "analyses"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    restaurant_id = Column(Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True)
    overall_sentiment = Column(String(50), nullable=False)
    result_json = Column(JSON, nullable=False)
    review_count = Column(Integer, nullable=False, default=0)
    last_review_at = Column(DateTime(timezone=True), nullable=True)
    model = Column(String(100), nullable=False, default="gpt-4o-mini")
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    restaurant = relationship("Restaurant", back_populates="analyses")


class AnalysisRun(Base):
    __tablename__ = "analysis_runs"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    analysis_id = Column(Integer, ForeignKey("analyses.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    analysis = relationship("Analysis")


class CompetitorSelection(Base):
    """A competitor the owner selected for one of their restaurants.

    The competitive set is exactly the MANUAL rows. PINNED rows from the removed suggestion
    flow are treated as selected; legacy DISMISSED rows are ignored.
    """
    __tablename__ = "competitor_selections"
    __table_args__ = (UniqueConstraint("restaurant_id", "competitor_id", name="uq_competitor_selection_pair"),)

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    restaurant_id = Column(Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True)
    competitor_id = Column(Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True)
    status = Column(String(20), nullable=False)  # MANUAL (legacy: PINNED, DISMISSED)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    competitor = relationship("Restaurant", foreign_keys=[competitor_id])


class SyncTarget(Base):
    __tablename__ = "sync_targets"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    target_type = Column(String(50), nullable=False)  # e.g., "place_id", "query", "region"
    value = Column(String(255), nullable=False)
    language_code = Column(String(10), default="en", nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    last_synced_at = Column(DateTime(timezone=True), nullable=True)


class SyncRun(Base):
    __tablename__ = "sync_runs"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    status = Column(String(50), default="PENDING", nullable=False)  # PENDING, RUNNING, COMPLETED, FAILED
    started_at = Column(DateTime(timezone=True), server_default=func.now())
    finished_at = Column(DateTime(timezone=True), nullable=True)
    restaurants_upserted = Column(Integer, default=0, nullable=False)
    reviews_upserted = Column(Integer, default=0, nullable=False)
    error_message = Column(Text, nullable=True)


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (UniqueConstraint("review_id", "channel", name="uq_notifications_review_channel"),)

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    restaurant_id = Column(Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True)
    review_id = Column(Integer, ForeignKey("reviews.id", ondelete="CASCADE"), nullable=False, index=True)
    sync_run_id = Column(Integer, ForeignKey("sync_runs.id", ondelete="SET NULL"), nullable=True, index=True)
    channel = Column(String(50), nullable=False, default="in_app")
    status = Column(String(50), nullable=False, default="PENDING")  # PENDING, SENT, FAILED
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    sent_at = Column(DateTime(timezone=True), nullable=True)

    # Relationships
    review = relationship("Review")


class CompetitorPlaybook(Base):
    """Cached Gap-to-Win competitive playbook for one restaurant."""
    __tablename__ = "competitor_playbooks"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    restaurant_id = Column(Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True)
    window_days = Column(Integer, nullable=False, default=60)
    competitor_ids_hash = Column(String(64), nullable=False)
    review_count_snapshot = Column(Integer, nullable=False, default=0)
    model = Column(String(100), nullable=False, default="gpt-4o-mini")
    result_json = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    restaurant = relationship("Restaurant")


class CompetitorStrikeAlert(Base):
    """Post-sync alert when a pinned competitor receives a cluster of low-rated reviews on one aspect."""
    __tablename__ = "competitor_strike_alerts"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    restaurant_id = Column(Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True)
    competitor_id = Column(Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True)
    sync_run_id = Column(Integer, ForeignKey("sync_runs.id", ondelete="SET NULL"), nullable=True, index=True)
    aspect = Column(String(50), nullable=False)
    cluster_count = Column(Integer, nullable=False)
    window_days = Column(Integer, nullable=False, default=7)
    summary = Column(Text, nullable=False)
    cited_review_ids = Column(JSON, nullable=False, default=list)
    status = Column(String(20), nullable=False, default="UNREAD")  # UNREAD, ACTIONED, DISMISSED
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    restaurant = relationship("Restaurant", foreign_keys=[restaurant_id])
    competitor = relationship("Restaurant", foreign_keys=[competitor_id])


class RestaurantSubscription(Base):
    """Plan assigned to one restaurant (no payment provider: admins set it). No row means FREE."""
    __tablename__ = "restaurant_subscriptions"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    restaurant_id = Column(Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    plan = Column(String(20), nullable=False, default="FREE")  # FREE, PRO, BUSINESS
    expires_at = Column(DateTime(timezone=True), nullable=True)  # null = never expires
    updated_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    restaurant = relationship("Restaurant", back_populates="subscription")

    def is_expired(self, now: datetime | None = None) -> bool:
        if self.expires_at is None:
            return False
        expires = self.expires_at if self.expires_at.tzinfo else self.expires_at.replace(tzinfo=timezone.utc)
        return expires <= (now or datetime.now(timezone.utc))


class UsageRecord(Base):
    """Monthly metered usage of a paid-cost feature for one restaurant (period is YYYY-MM, UTC)."""
    __tablename__ = "usage_records"
    __table_args__ = (UniqueConstraint("restaurant_id", "metric", "period", name="uq_usage_restaurant_metric_period"),)

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    restaurant_id = Column(Integer, ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True)
    metric = Column(String(50), nullable=False)
    period = Column(String(7), nullable=False)
    count = Column(Integer, nullable=False, default=0)
