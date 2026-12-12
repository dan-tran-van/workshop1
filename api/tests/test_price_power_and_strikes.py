import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

# Support invocation both from the repository root and from api/.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.models import CompetitorSelection, CompetitorStrikeAlert, Review
from app.services.notifications import detect_and_record_strike_alerts
from tests.support import BackendTestCase, settings

PASSWORD = "secure-test-password-123"


class PricePowerAndStrikeAlertsTestCase(BackendTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.resources.enter_context(patch.object(settings, "MIN_REVIEWS_PER_CRITERION", 2))
        self.place_counter = 0
        self.review_counter = 0

    def place(self, name: str) -> dict:
        self.place_counter += 1
        return self.restaurant(
            google_place_id=f"pp-place-{self.place_counter}",
            name=name,
            user_rating_count=100,
        )

    def add_reviews(self, restaurant_id: int, text: str, ratings: list[float], days_ago: int = 1) -> list[Review]:
        created: list[Review] = []
        now = datetime.now(timezone.utc)
        for rating in ratings:
            self.review_counter += 1
            rev = Review(
                restaurant_id=restaurant_id,
                author_name="Guest",
                rating=rating,
                text=text,
                published_at=now - timedelta(days=days_ago, minutes=self.review_counter),
            )
            self.db.add(rev)
            self.db.flush()
            created.append(rev)
        self.db.commit()
        return created

    def create_account(self, role: str, email: str, restaurant_ids: list[int] | None = None) -> None:
        res = self.client.post("/admin/users", json={
            "email": email,
            "full_name": role.title(),
            "password": PASSWORD,
            "role": role,
            "restaurant_ids": restaurant_ids or [],
        })
        self.assertEqual(res.status_code, 201, res.text)

    def login_as(self, email: str) -> None:
        res = self.client.post("/auth/login", json={"email": email, "password": PASSWORD})
        self.assertEqual(res.status_code, 200, res.text)
        self.client.headers.update({"Authorization": f"Bearer {res.json()['access_token']}"})

    def test_price_power_requires_ai_and_pinecone(self) -> None:
        own = self.place("Own Kitchen")
        self.create_account("OWNER", "pp@example.com", [own["id"]])
        self.login_as("pp@example.com")

        with patch.object(settings, "OPENAI_API_KEY", ""), patch.object(settings, "PINECONE_API_KEY", ""):
            res = self.client.get(f"/restaurants/{own['id']}/competitors/price-power")
            self.assertEqual(res.status_code, 503, res.text)

    def test_price_power_happy_path_and_grounding_fallback(self) -> None:
        own = self.place("Own Kitchen")
        rival = self.place("Rival Diner")
        own_revs = self.add_reviews(own["id"], "Amazing food and great price value!", [5.0, 5.0])
        rival_revs = self.add_reviews(rival["id"], "Overpriced small portion and bland food.", [2.0, 2.0])
        self.select_competitors(own["id"], rival["id"])

        self.create_account("OWNER", "pp2@example.com", [own["id"]])
        self.login_as("pp2@example.com")

        def fake_search(db, query, restaurant_ids=None, **kwargs):
            rows = db.query(Review).filter(Review.restaurant_id.in_(restaurant_ids or [])).all()
            return {"mode": "semantic", "results": [{"id": r.id} for r in rows]}

        good_out = MagicMock()
        good_out.model_dump.return_value = {
            "items": [{
                "category": "SAFE_PRICE_RAISE",
                "topic": "Signature Bowls",
                "own_avg_rating": 5.0,
                "rival_avg_rating": 2.0,
                "price_mentions": 2,
                "food_mentions": 2,
                "recommendation": "Safe room for +$1 on signature bowls.",
                "cited_own_review_ids": [own_revs[0].id],
                "cited_rival_review_ids": [rival_revs[0].id],
            }]
        }
        fake_chain = MagicMock()
        fake_chain.invoke.return_value = good_out

        with patch.object(settings, "OPENAI_API_KEY", "test-key"), \
             patch.object(settings, "PINECONE_API_KEY", "pc-key"), \
             patch.object(settings, "PINECONE_INDEX_NAME", "idx"), \
             patch("app.services.price_power.search_reviews", side_effect=fake_search), \
             patch("app.services.price_power.build_structured_chain", return_value=fake_chain):
            res = self.client.get(f"/restaurants/{own['id']}/competitors/price-power")
            self.assertEqual(res.status_code, 200, res.text)
            body = res.json()
            self.assertEqual(body["model"], settings.OPENAI_MODEL)
            self.assertEqual(body["items"][0]["category"], "SAFE_PRICE_RAISE")

        # Bad cited ID triggers retry + heuristic-fallback.
        bad_out = MagicMock()
        bad_out.model_dump.return_value = {
            "items": [{
                "category": "VALUE_LEAK",
                "topic": "Portions",
                "own_avg_rating": 3.0,
                "rival_avg_rating": 2.0,
                "price_mentions": 1,
                "food_mentions": 1,
                "recommendation": "Adjust portion.",
                "cited_own_review_ids": [999999],
                "cited_rival_review_ids": [],
            }]
        }
        fake_chain.invoke.reset_mock()
        fake_chain.invoke.return_value = bad_out
        with patch.object(settings, "OPENAI_API_KEY", "test-key"), \
             patch.object(settings, "PINECONE_API_KEY", "pc-key"), \
             patch.object(settings, "PINECONE_INDEX_NAME", "idx"), \
             patch("app.services.price_power.search_reviews", side_effect=fake_search), \
             patch("app.services.price_power.build_structured_chain", return_value=fake_chain):
            res2 = self.client.get(f"/restaurants/{own['id']}/competitors/price-power")
            self.assertEqual(res2.status_code, 200, res2.text)
            self.assertEqual(fake_chain.invoke.call_count, 2)
            self.assertEqual(res2.json()["model"], "heuristic-fallback")

    def test_strike_alerts_cluster_dedupe_and_patch(self) -> None:
        own = self.place("Own Kitchen")
        rival = self.place("Rival Spot")
        self.db.add(CompetitorSelection(restaurant_id=own["id"], competitor_id=rival["id"], status="PINNED"))
        self.db.commit()

        rival_revs = self.add_reviews(rival["id"], "Long wait and slow service on Friday!", [2.0, 1.5, 2.0], days_ago=1)
        alerts = detect_and_record_strike_alerts(self.db, rival_revs, sync_run_id=None)
        self.assertGreaterEqual(len(alerts), 1)

        # Deduplicates when called again for the same unread window.
        alerts_again = detect_and_record_strike_alerts(self.db, rival_revs, sync_run_id=None)
        self.assertEqual(alerts_again, [])

        self.create_account("OWNER", "strike@example.com", [own["id"]])
        self.login_as("strike@example.com")

        res_list = self.client.get(f"/restaurants/{own['id']}/competitors/strike-alerts?status=UNREAD")
        self.assertEqual(res_list.status_code, 200, res_list.text)
        listed = res_list.json()
        self.assertTrue(len(listed) >= 1)
        alert_id = listed[0]["id"]

        res_patch = self.client.patch(
            f"/restaurants/{own['id']}/competitors/strike-alerts/{alert_id}",
            json={"status": "ACTIONED"},
        )
        self.assertEqual(res_patch.status_code, 200, res_patch.text)
        self.assertEqual(res_patch.json()["status"], "ACTIONED")
