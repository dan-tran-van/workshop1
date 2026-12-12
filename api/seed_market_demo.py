"""Seed a market-comparison demo scenario for the owner's hotpot restaurant in District 2.

The scenario gives "Kichi Kichi Vincom Thảo Điền" and five nearby rivals enough reviews per
criterion to fill the gap table (US-02) with every label:

- Learn from rivals: service and wait time (Haidilao leads service).
- Attack opportunity: price (Kichi Kichi is good value, rivals are pricey).
- Keep: food, hygiene, ambience.

Each review talks about one criterion, so its star rating scores exactly that criterion. Every
sentence is checked against the app's keyword detector before anything is written. The script is
idempotent: reviews it created (external_review_id "market-demo:...") are replaced on each run,
and competitor picks are added without removing picks that already exist.

Usage (from api/):  python seed_market_demo.py [--dry-run] [--skip-embeddings]
"""

import argparse
import os
import random
import sys
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from sqlalchemy.orm import Session

from app.config import settings
from app.database import Base, SessionLocal, engine
from app.models import CompetitorSelection, Restaurant, Review, User
from app.services.analysis import ASPECTS_KEYWORDS
from app.services.competitors import build_gap_table

ID_PREFIX = "market-demo"
OWNER_EMAIL = "demo.owner@example.test"
TARGET_NAME = "Kichi Kichi Vincom Thảo Điền"

# Average star rating per criterion. With N reviews per criterion the mean is reproduced exactly
# to the nearest 1/N. Order: food, service, wait_time, hygiene, ambience, price.
ASPECT_ORDER = ("food", "service", "wait_time", "hygiene", "ambience", "price")
PROFILES: List[Tuple[str, int, Tuple[float, ...]]] = [
    # (restaurant name, reviews per criterion, targets)
    (TARGET_NAME, 7, (4.1, 3.0, 2.5, 4.0, 3.7, 4.6)),
    ("Haidilao Huoguo Estella Place", 5, (4.6, 5.0, 3.0, 4.6, 4.2, 2.6)),
    ("Meat & Meet BBQ - Estella", 5, (4.2, 3.8, 3.8, 3.8, 4.0, 3.2)),
    ("BBQ Plan-K Masteri", 5, (4.0, 3.8, 4.0, 3.6, 3.6, 3.6)),
    ("LONG WANG Tầng Trệt Cantavil An Phú", 5, (3.8, 3.6, 3.6, 3.8, 3.4, 3.0)),
    ("iSushi Thiso Mall Mai Chí Thọ", 5, (4.0, 4.0, 4.0, 4.2, 3.8, 3.4)),
]

# One-criterion sentences, by sentiment. Each must trigger exactly its own criterion.
SENTENCES: Dict[str, Dict[str, List[str]]] = {
    "food": {
        "pos": [
            "The broth was rich and every dish came out hot.",
            "Beef slices were fresh and the dipping sauces had great flavor.",
            "Delicious food, the mushroom broth is my favourite.",
            "Nước lẩu đậm đà, thịt bò rất tươi.",
            "Món nào cũng ngon, nước chấm vừa miệng.",
        ],
        "mid": [
            "Food was decent but nothing special this visit.",
            "The broth tasted fine, the meat was a little thin.",
            "Đồ ăn tạm được, nước lẩu hơi nhạt.",
        ],
        "neg": [
            "The meat did not taste fresh and the broth was bland.",
            "Several dish refills came out lukewarm and soggy.",
            "Thịt không tươi, nước lẩu không có vị gì.",
        ],
    },
    "service": {
        "pos": [
            "Staff were attentive and refilled the broth before we asked.",
            "Super friendly service, they even made noodles in front of us.",
            "Nhân viên phục vụ rất nhiệt tình và chu đáo.",
            "The staff went above and beyond for my kid's birthday.",
        ],
        "mid": [
            "Service was okay, we had to wave twice to get attention.",
            "Nhân viên lịch sự nhưng hơi lơ là khách.",
            "Staff were polite but stretched thin.",
        ],
        "neg": [
            "Staff ignored us and were rude when we asked for more sauce.",
            "Nobody came to check on us, the service felt careless.",
            "Thái độ nhân viên khó chịu, gọi mãi mới có người ra.",
            "The staff seemed annoyed whenever we called them.",
        ],
    },
    "wait_time": {
        "pos": [
            "We got seated quickly and the conveyor was full of plates.",
            "Fast seating even at dinner, no queue at all.",
            "Không phải chờ, vào là có chỗ ngồi ngay.",
        ],
        "mid": [
            "Had to wait about 15 minutes for a seat, which is okay.",
            "Chờ khoảng mười lăm phút mới có chỗ, cũng được.",
            "A short queue at the door but it moved along.",
        ],
        "neg": [
            "We waited 45 minutes for a seat even with a booking.",
            "The queue at the door was huge and nobody managed it.",
            "Chờ hơn 40 phút mới được vào, quá lâu.",
            "Plates on the conveyor took ages to come round, long wait between items.",
        ],
    },
    "hygiene": {
        "pos": [
            "Very clean place, the counters were wiped after every guest.",
            "Spotless restroom and a clean dining area.",
            "Quán sạch sẽ, nhà vệ sinh được lau thường xuyên.",
        ],
        "mid": [
            "Mostly clean, but the floor near the counter was sticky.",
            "Khu vực ăn tạm sạch, sàn hơi trơn.",
        ],
        "neg": [
            "The restroom was dirty and there was a bad smell near the kitchen.",
            "Sàn nhà bẩn, có mùi khó chịu gần bếp.",
            "Sticky surfaces and a dirty floor, hygiene needs work.",
        ],
    },
    "ambience": {
        "pos": [
            "Lovely cozy atmosphere, great for a family night out.",
            "Nice decor and relaxed music, the vibe is great.",
            "Không gian ấm cúng, trang trí đẹp mắt.",
        ],
        "mid": [
            "The atmosphere is fine, a bit plain for a mall restaurant.",
            "Không gian bình thường, hơi chật vào cuối tuần.",
        ],
        "neg": [
            "Way too loud, we could not hear each other over the music.",
            "Không gian chật chội và ồn ào.",
            "Cramped seating and loud mall noise all evening.",
        ],
    },
    "price": {
        "pos": [
            "Great value for an all-you-can-eat hotpot.",
            "Very affordable, the buffet is worth every dong.",
            "Giá hợp lý so với chất lượng, rất đáng tiền.",
            "Fair price for the amount you get, good value for families.",
        ],
        "mid": [
            "A bit pricey but still fair for the mall.",
            "Giá hơi cao nhưng chấp nhận được.",
        ],
        "neg": [
            "Way too expensive for what you get, the bill shocked us.",
            "Giá quá đắt, hóa đơn cao hơn dự kiến nhiều.",
            "Overpriced, the cost for four people was ridiculous.",
        ],
    },
}

# Neutral closers that must not trigger any criterion.
FILLERS = [
    "We came with friends on a Saturday.",
    "Went for a birthday dinner.",
    "Will come back again.",
    "Came here after shopping at the mall.",
    "Đi cùng gia đình cuối tuần.",
    "Sẽ quay lại lần sau.",
    "",
]

FIRST_NAMES = ["Minh", "Linh", "Huy", "Trang", "Quân", "Thảo", "Khoa", "Ngọc", "Duy", "Vy",
               "An", "Bảo", "Hà", "Long", "Mai", "Tuấn", "Emily", "Daniel", "Sophie", "Kenji"]
LAST_NAMES = ["Nguyễn", "Trần", "Lê", "Phạm", "Hoàng", "Võ", "Đặng", "Bùi", "Đỗ", "Huỳnh",
              "Carter", "Park", "Tanaka", "Müller"]


def detected_aspects(text: str) -> List[str]:
    lowered = text.lower()
    return [aspect for aspect, keywords in ASPECTS_KEYWORDS.items() if any(k in lowered for k in keywords)]


def check_sentence_bank() -> None:
    """Fail before writing anything if a sentence would also score another criterion."""
    problems = []
    for aspect, by_tone in SENTENCES.items():
        for sentences in by_tone.values():
            for sentence in sentences:
                found = detected_aspects(sentence)
                if found != [aspect]:
                    problems.append(f"[{aspect}] {sentence!r} -> {found}")
    for filler in FILLERS:
        if detected_aspects(filler):
            problems.append(f"[filler] {filler!r} -> {detected_aspects(filler)}")
    if problems:
        raise SystemExit("Sentence bank leaks into other criteria:\n  " + "\n  ".join(problems))


def ratings_for(target: float, count: int) -> List[int]:
    """Whole-star ratings whose mean is the target, to the nearest 1/count."""
    low = max(1, min(5, int(target)))
    high_count = round((target - low) * count) if low < 5 else 0
    ratings = [low + 1] * high_count + [low] * (count - high_count)
    # Spread equal pairs one star apart (mean unchanged) so a criterion mixes praise and complaints.
    for i in range(0, len(ratings) - 1, 3):
        if ratings[i] == ratings[i + 1] and 2 <= ratings[i] <= 4:
            ratings[i] -= 1
            ratings[i + 1] += 1
    return ratings


def tone_for(rating: int) -> str:
    return "pos" if rating >= 4 else "mid" if rating == 3 else "neg"


class SentencePicker:
    """Draws sentences without repeats until a pool is used up, then reshuffles it."""

    def __init__(self, rng: random.Random) -> None:
        self.rng = rng
        self.pools: Dict[Tuple[str, str], List[str]] = {}

    def pick(self, aspect: str, tone: str) -> str:
        pool = self.pools.get((aspect, tone))
        if not pool:
            pool = list(SENTENCES[aspect][tone])
            self.rng.shuffle(pool)
            self.pools[(aspect, tone)] = pool
        return pool.pop()


def build_reviews(restaurant: Restaurant, per_aspect: int, targets: Sequence[float], rng: random.Random) -> List[Review]:
    now = datetime.now(timezone.utc)
    reviews: List[Review] = []
    serial = 0
    picker = SentencePicker(rng)
    for aspect, target in zip(ASPECT_ORDER, targets):
        for rating in ratings_for(target, per_aspect):
            serial += 1
            sentence = picker.pick(aspect, tone_for(rating))
            filler = rng.choice(FILLERS)
            text = f"{sentence} {filler}".strip()
            reviews.append(Review(
                restaurant_id=restaurant.id,
                external_review_id=f"{ID_PREFIX}:{restaurant.id}:{serial}",
                author_name=f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}",
                author_uri=None,
                rating=float(rating),
                text=text,
                published_at=now - timedelta(days=rng.randint(1, 120), hours=rng.randint(0, 23)),
            ))
    return reviews


def find_restaurant(db: Session, name: str) -> Restaurant:
    restaurant = db.query(Restaurant).filter(Restaurant.name == name).first()
    if restaurant is None:
        raise SystemExit(f"Restaurant {name!r} not found. Run seed.py first.")
    return restaurant


def seed(db: Session, dry_run: bool) -> Tuple[Restaurant, List[int]]:
    rng = random.Random(20261212)
    restaurants = [(find_restaurant(db, name), per, targets) for name, per, targets in PROFILES]
    target = restaurants[0][0]

    removed = db.query(Review).filter(Review.external_review_id.like(f"{ID_PREFIX}:%")).delete(synchronize_session=False)
    new_reviews: List[Review] = []
    for restaurant, per_aspect, targets in restaurants:
        batch = build_reviews(restaurant, per_aspect, targets, rng)
        new_reviews.extend(batch)
        print(f"  {restaurant.id:>3} {restaurant.name}: {len(batch)} reviews")
    db.add_all(new_reviews)

    owner: Optional[User] = db.query(User).filter(User.email == OWNER_EMAIL).first()
    existing = {
        row.competitor_id
        for row in db.query(CompetitorSelection).filter(CompetitorSelection.restaurant_id == target.id)
    }
    added = 0
    for competitor, _, _ in restaurants[1:]:
        if competitor.id not in existing:
            db.add(CompetitorSelection(
                restaurant_id=target.id,
                competitor_id=competitor.id,
                status="MANUAL",
                created_by_user_id=owner.id if owner else None,
            ))
            added += 1
    db.flush()
    print(f"Replaced {removed} old demo reviews with {len(new_reviews)}; added {added} competitor picks for {target.name}.")

    if dry_run:
        print_gap_table(db, target)
        db.rollback()
        print("Dry run: nothing was saved.")
        return target, []
    db.commit()
    return target, [review.id for review in new_reviews]


def print_gap_table(db: Session, target: Restaurant) -> None:
    table = build_gap_table(db, target)
    print(f"\nGap table for {target.name} ({table['competitors_considered']} competitors scored):")
    for row in table["rows"]:
        leader = row["leader"]["name"] if row["leader"] else "-"
        print(
            f"  {row['aspect']:<10} {row['status']:<17} own={row['own_score']} "
            f"rivals={row['competitor_avg']} gap={row['gap_vs_avg']} leader={leader}"
        )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Seed the market-comparison demo scenario.")
    parser.add_argument("--dry-run", action="store_true", help="Show the resulting gap table without saving.")
    parser.add_argument("--skip-embeddings", action="store_true", help="Do not index the new reviews in Pinecone.")
    args = parser.parse_args(argv)

    check_sentence_bank()
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        target, review_ids = seed(db, args.dry_run)
        if args.dry_run:
            return 0
        print_gap_table(db, target)
        if review_ids and not args.skip_embeddings and settings.PINECONE_API_KEY and settings.PINECONE_INDEX_NAME:
            from app.services.vector_store import ensure_review_embeddings

            indexed = ensure_review_embeddings(db, review_ids)
            print(f"Indexed {indexed} new review vectors in Pinecone.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
