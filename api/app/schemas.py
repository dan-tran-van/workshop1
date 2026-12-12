from datetime import datetime
from typing import List, Optional, Any, Dict, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator


UserRole = Literal["OWNER", "ANALYST", "ADMIN"]


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=320)
    password: str = Field(..., min_length=1, max_length=128)


class BootstrapRequest(LoginRequest):
    full_name: str = Field(..., min_length=1, max_length=255)
    setup_key: str = Field(..., min_length=1, max_length=512)


class UserCreate(LoginRequest):
    full_name: str = Field(..., min_length=1, max_length=255)
    role: UserRole = "OWNER"
    restaurant_ids: List[int] = Field(default_factory=list)


class UserUpdate(BaseModel):
    role: Optional[UserRole] = None
    is_active: Optional[bool] = None
    restaurant_ids: Optional[List[int]] = None


class UserResponse(BaseModel):
    id: int
    email: str
    full_name: str
    role: UserRole
    is_active: bool
    restaurant_ids: List[int] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserResponse


class AuthSetupResponse(BaseModel):
    setup_required: bool


# --------------------------------------------------------
# Aspect & Analysis Inner Result Structures
# --------------------------------------------------------
class AspectBreakdown(BaseModel):
    aspect: str  # food, service, wait_time, hygiene, ambience, price
    sentiment: Literal["POSITIVE", "NEGATIVE", "NEUTRAL", "MIXED"]
    score: Optional[float] = None  # e.g., 1 to 5 scale
    summary: str
    highlights: List[str] = Field(default_factory=list)


class ImprovementSuggestion(BaseModel):
    priority: Literal["HIGH", "MEDIUM", "LOW"]
    aspect: str
    issue: str
    recommended_action: str
    expected_impact: str


class StrengthItem(BaseModel):
    aspect: str
    strength: str
    marketing_tip: Optional[str] = None


class AnalysisResultPayload(BaseModel):
    overall_sentiment: Literal["POSITIVE", "NEGATIVE", "NEUTRAL", "MIXED"]
    summary: str
    estimated_rating_trend: Literal["IMPROVING", "STABLE", "DECLINING"]
    aspect_breakdown: List[AspectBreakdown] = Field(default_factory=list)
    prioritized_improvements: List[ImprovementSuggestion] = Field(default_factory=list)
    strengths_to_keep: List[StrengthItem] = Field(default_factory=list)


# --------------------------------------------------------
# Review Schemas
# --------------------------------------------------------
class ReviewBase(BaseModel):
    author_name: str
    author_uri: Optional[str] = None
    rating: float = Field(..., ge=1.0, le=5.0)
    text: str
    published_at: datetime
    external_review_id: Optional[str] = None


class ReviewCreate(ReviewBase):
    restaurant_id: Optional[int] = None


class ReviewDetectionRequest(BaseModel):
    restaurant_id: Optional[int] = None
    author_name: str = "Anonymous"
    rating: float = Field(..., ge=1.0, le=5.0)
    text: str = Field(..., min_length=1)
    external_review_id: Optional[str] = None


class ReviewDetectionResponse(BaseModel):
    decision: Literal["ACCEPT", "DUPLICATE", "SPAM"]
    is_duplicate: bool
    is_spam: bool
    confidence: float
    reasons: List[str] = Field(default_factory=list)
    matched_review_id: Optional[int] = None


class ReviewResponse(ReviewBase):
    id: int
    restaurant_id: int

    model_config = ConfigDict(from_attributes=True)


class ReviewSearchResult(ReviewResponse):
    restaurant_name: str
    similarity: Optional[float] = None
    match_type: Literal["semantic", "keyword"]


class ReviewSearchResponse(BaseModel):
    query: str
    mode: Literal["semantic", "keyword_fallback"]
    model: Optional[str] = None
    results: List[ReviewSearchResult] = Field(default_factory=list)


# --------------------------------------------------------
# Analysis Schemas
# --------------------------------------------------------
class AnalysisBase(BaseModel):
    overall_sentiment: str
    result_json: Dict[str, Any]
    review_count: int
    last_review_at: Optional[datetime] = None
    model: str = "gpt-4o-mini"


class AnalysisCreate(AnalysisBase):
    restaurant_id: int


class AnalysisResponse(AnalysisBase):
    id: int
    restaurant_id: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AnalysisHistoryResponse(BaseModel):
    id: int
    created_at: datetime
    analysis: AnalysisResponse

    model_config = ConfigDict(from_attributes=True)


class TriggerAnalysisRequest(BaseModel):
    force_refresh: bool = False
    model: Optional[str] = None


# --------------------------------------------------------
# Restaurant Schemas
# --------------------------------------------------------
class RestaurantBase(BaseModel):
    google_place_id: str
    name: str
    address: Optional[str] = None
    google_rating: Optional[float] = Field(default=None, ge=1.0, le=5.0)
    user_rating_count: Optional[int] = Field(default=None, ge=0)


class RestaurantCreate(RestaurantBase):
    pass


class RestaurantUpdate(BaseModel):
    name: Optional[str] = None
    address: Optional[str] = None
    google_rating: Optional[float] = None
    user_rating_count: Optional[int] = None
    last_synced_at: Optional[datetime] = None


class RestaurantResponse(RestaurantBase):
    id: int
    last_synced_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    review_count: Optional[int] = 0
    plan: str = "FREE"

    model_config = ConfigDict(from_attributes=True)


class RestaurantDetailResponse(RestaurantResponse):
    reviews: List[ReviewResponse] = Field(default_factory=list)
    latest_analysis: Optional[AnalysisResponse] = None

    model_config = ConfigDict(from_attributes=True)


# --------------------------------------------------------
# Sync Job Schemas
# --------------------------------------------------------
class SyncTargetBase(BaseModel):
    target_type: str  # place_id, query, region
    value: str
    language_code: str = "en"
    is_active: bool = True


class SyncTargetCreate(SyncTargetBase):
    pass


class SyncTargetResponse(SyncTargetBase):
    id: int
    last_synced_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class SyncRunResponse(BaseModel):
    id: int
    status: str
    started_at: datetime
    finished_at: Optional[datetime] = None
    restaurants_upserted: int
    reviews_upserted: int
    error_message: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


# --------------------------------------------------------
# Market Comparison Schemas (US-01 competitive set, US-02 gap)
# --------------------------------------------------------
GapStatus = Literal["LEARN", "KEEP", "ATTACK", "INSUFFICIENT_DATA"]


class CompetitorItem(BaseModel):
    restaurant_id: int
    name: str
    address: Optional[str] = None
    google_rating: Optional[float] = None
    user_rating_count: Optional[int] = None
    collected_review_count: int
    # Not available in the current datasets; kept in the contract for the radius/cuisine roadmap.
    distance_m: Optional[float] = None
    cuisine: Optional[str] = None
    price_level: Optional[int] = None
    scorable: bool


class CompetitiveSetResponse(BaseModel):
    restaurant_id: int
    generated_at: datetime
    competitors: List[CompetitorItem]
    scored_competitor_count: int
    can_edit: bool
    notice: Optional[str] = None


class CompetitorCandidate(BaseModel):
    restaurant_id: int
    name: str
    address: Optional[str] = None
    google_rating: Optional[float] = None
    user_rating_count: Optional[int] = None
    collected_review_count: int


class GapLeader(BaseModel):
    restaurant_id: int
    name: str
    score: float


class GapRow(BaseModel):
    aspect: str
    own_score: Optional[float] = None
    own_mentions: int
    competitor_avg: Optional[float] = None
    competitors_scored: int
    leader: Optional[GapLeader] = None
    gap_vs_avg: Optional[float] = None
    gap_vs_leader: Optional[float] = None
    status: GapStatus
    insufficient_reason: Optional[str] = None


class GapTableResponse(BaseModel):
    restaurant_id: int
    generated_at: datetime
    min_reviews_per_criterion: int
    tie_margin: float
    weak_competitor_avg: float
    competitors_considered: int
    rows: List[GapRow]


class GapEvidence(BaseModel):
    review_id: int
    restaurant_id: int
    restaurant_name: str
    is_own: bool
    rating: float
    text: str
    published_at: datetime


class GapExplanationResponse(BaseModel):
    aspect: str
    status: GapStatus
    explanation: str
    evidence: List[GapEvidence]
    model: str


# --------------------------------------------------------
# Manager Chatbot Schemas
# --------------------------------------------------------
CHAT_MAX_MESSAGE_LENGTH = 1000
CHAT_MAX_HISTORY_CONTENT_LENGTH = 4000
CHAT_MAX_HISTORY_TURNS = 10


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=CHAT_MAX_HISTORY_CONTENT_LENGTH)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=CHAT_MAX_MESSAGE_LENGTH)
    # Stateless chat: the client sends the earlier turns back with every message.
    history: List[ChatTurn] = Field(default_factory=list, max_length=CHAT_MAX_HISTORY_TURNS * 2)

    @field_validator("message")
    @classmethod
    def message_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Message must not be blank")
        return value.strip()


class ChatSource(BaseModel):
    review_id: int
    author_name: str
    rating: float
    text: str
    published_at: datetime


class ChatResponse(BaseModel):
    answer: str
    sources: List[ChatSource] = Field(default_factory=list)
    analysis_id: Optional[int] = None
    retrieval_mode: Literal["semantic", "keyword", "recent"]
    model: str


# --------------------------------------------------------
# Notification Schemas
# --------------------------------------------------------
class NotificationResponse(BaseModel):
    id: int
    restaurant_id: int
    review_id: int
    sync_run_id: Optional[int] = None
    channel: str
    status: str
    error_message: Optional[str] = None
    created_at: datetime
    sent_at: Optional[datetime] = None
    review: ReviewResponse

    model_config = ConfigDict(from_attributes=True)


# --------------------------------------------------------
# Gap-to-Win Playbook & Media Schemas (Phase 1)
# --------------------------------------------------------
PlaybookTone = Literal[
    "hospitality",
    "celebratory",
    "storytelling",
    "value_focused",
    "playful",
    "confident",
]


class PlaybookRequest(BaseModel):
    window_days: int = Field(60, ge=7, le=365)
    force_refresh: bool = False
    tone: PlaybookTone = "hospitality"
    custom_prompt: Optional[str] = Field(None, max_length=500)

    @field_validator("custom_prompt")
    @classmethod
    def normalize_custom_prompt(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class PlaybookEvidenceQuote(BaseModel):
    review_id: int
    restaurant_id: int
    restaurant_name: str
    rating: float
    text: str
    published_at: datetime
    side: Literal["RIVAL", "OWN"]


class RivalWeaknessItem(BaseModel):
    aspect: str
    competitor_id: int
    competitor_name: str
    score_gap: float
    shift_or_dish_pattern: str
    summary: str
    cited_review_ids: List[int] = Field(default_factory=list)


class OperationalMoveItem(BaseModel):
    title: str
    target_aspect: str
    action: str
    expected_impact: str


class MarketingAssetItem(BaseModel):
    channel: Literal["GOOGLE_POST", "SOCIAL_CAPTION", "MENU_CALLOUT"]
    headline: str
    body: str
    overlay_text: str
    image_prompt: str
    cited_own_review_ids: List[int] = Field(default_factory=list)


class PlaybookResponse(BaseModel):
    restaurant_id: int
    window_days: int
    generated_at: datetime
    cached: bool
    model: str
    tone: Optional[PlaybookTone] = None
    custom_prompt: Optional[str] = None
    rival_weaknesses: List[RivalWeaknessItem] = Field(default_factory=list)
    operational_moves: List[OperationalMoveItem] = Field(default_factory=list)
    marketing_assets: List[MarketingAssetItem] = Field(default_factory=list)
    evidence: List[PlaybookEvidenceQuote] = Field(default_factory=list)


class PlaybookMediaRequest(BaseModel):
    channel: Literal["GOOGLE_POST", "SOCIAL_CAPTION"] = "SOCIAL_CAPTION"
    headline: str = Field(..., min_length=1, max_length=120)
    overlay_text: str = Field(..., min_length=1, max_length=80)
    image_prompt: str = Field(..., min_length=1, max_length=1000)
    quote_text: Optional[str] = Field(None, max_length=300)
    aspect_ratio: Literal["1:1", "16:9"] = "1:1"
    tone: PlaybookTone = "hospitality"
    custom_prompt: Optional[str] = Field(None, max_length=300)


# --------------------------------------------------------
# Menu Price-Power Radar & Strike Alerts Schemas (Phase 2)
# --------------------------------------------------------
PricePowerCategory = Literal["SAFE_PRICE_RAISE", "VALUE_LEAK", "COUNTER_SPECIAL"]


class PricePowerItem(BaseModel):
    category: PricePowerCategory
    topic: str
    own_avg_rating: Optional[float] = None
    rival_avg_rating: Optional[float] = None
    price_mentions: int = 0
    food_mentions: int = 0
    recommendation: str
    cited_own_review_ids: List[int] = Field(default_factory=list)
    cited_rival_review_ids: List[int] = Field(default_factory=list)


class PricePowerResponse(BaseModel):
    restaurant_id: int
    window_days: int
    generated_at: datetime
    model: str
    items: List[PricePowerItem] = Field(default_factory=list)
    evidence: List[PlaybookEvidenceQuote] = Field(default_factory=list)


class StrikeAlertResponse(BaseModel):
    id: int
    restaurant_id: int
    competitor_id: int
    competitor_name: str
    sync_run_id: Optional[int] = None
    aspect: str
    cluster_count: int
    window_days: int
    summary: str
    cited_review_ids: List[int] = Field(default_factory=list)
    status: Literal["UNREAD", "ACTIONED", "DISMISSED"]
    created_at: datetime


class StrikeAlertStatusRequest(BaseModel):
    status: Literal["UNREAD", "ACTIONED", "DISMISSED"]


# --------------------------------------------------------
# Plans, entitlements and usage
# --------------------------------------------------------
PlanName = Literal["FREE", "PRO", "BUSINESS"]


class SubscriptionUpdate(BaseModel):
    plan: PlanName
    expires_at: Optional[datetime] = None


class SubscriptionResponse(BaseModel):
    restaurant_id: int
    plan: PlanName
    stored_plan: PlanName
    expires_at: Optional[datetime] = None
    expired: bool = False


class FeatureEntitlement(BaseModel):
    feature: str
    enabled: bool
    required_plan: PlanName


class QuotaStatus(BaseModel):
    metric: str
    feature: str
    limit: Optional[int] = None  # None = unlimited; 0 = not available on this plan
    used: int
    remaining: Optional[int] = None
    resets_at: datetime


class QuotaLimit(BaseModel):
    metric: str
    feature: str
    limit: Optional[int] = None  # None = unlimited; 0 = not available on this plan


class CompetitorCapacity(BaseModel):
    limit: Optional[int] = None  # None = unlimited
    used: int


class RoadmapFeature(BaseModel):
    feature: str
    title: str
    description: str
    planned_plan: PlanName
    status: Literal["planned"] = "planned"


class EntitlementsResponse(BaseModel):
    restaurant_id: int
    plan: PlanName
    price_usd_per_month: int = 0
    expires_at: Optional[datetime] = None
    features: List[FeatureEntitlement]
    quotas: List[QuotaStatus]
    competitors: CompetitorCapacity
    roadmap: List[RoadmapFeature] = Field(default_factory=list)


class PlanFeature(BaseModel):
    feature: str
    included: bool


class PlanInfo(BaseModel):
    plan: PlanName
    price_usd_per_month: int
    features: List[PlanFeature]
    quotas: List[QuotaLimit]
    competitor_limit: Optional[int] = None  # None = unlimited


class PlansResponse(BaseModel):
    plans: List[PlanInfo]
    roadmap: List[RoadmapFeature]
