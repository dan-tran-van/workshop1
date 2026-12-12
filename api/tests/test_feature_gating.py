import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

# Support invocation both from the repository root and from api/.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.support import BackendTestCase
from app.models import UsageRecord
from app.services.entitlements import PLAN_LIMITS, current_period


class TestFeatureGating(BackendTestCase):
    fixture_plan = None  # use real RestaurantSubscription rows

    def setUp(self) -> None:
        super().setUp()
        self.admin_headers = dict(self.client.headers)
        self.rest = self.restaurant()
        self.review(self.rest["id"])
        self.base = f"/restaurants/{self.rest['id']}"

    def as_admin(self) -> None:
        self.client.headers.update(self.admin_headers)

    def set_plan(self, restaurant_id: int, plan: str, expires_at: datetime | None = None) -> dict:
        self.as_admin()
        response = self.client.put(
            f"/admin/restaurants/{restaurant_id}/subscription",
            json={"plan": plan, "expires_at": expires_at.isoformat() if expires_at else None},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def create_user_and_login(self, role: str, email: str, restaurant_ids: list[int] | None = None) -> None:
        self.as_admin()
        response = self.client.post("/admin/users", json={
            "email": email, "full_name": role.title(), "password": "secure-test-password-123",
            "role": role, "restaurant_ids": restaurant_ids or [],
        })
        self.assertEqual(response.status_code, 201, response.text)
        login = self.client.post("/auth/login", json={"email": email, "password": "secure-test-password-123"})
        self.client.headers.update({"Authorization": f"Bearer {login.json()['access_token']}"})

    def usage(self, metric: str) -> int:
        self.db.expire_all()
        row = self.db.query(UsageRecord).filter_by(restaurant_id=self.rest["id"], metric=metric,
                                                   period=current_period()).first()
        return row.count if row else 0

    # ---- plan assignment -------------------------------------------------------------
    def test_new_restaurant_defaults_to_free_and_exposes_plan(self) -> None:
        self.assertEqual(self.rest["plan"], "FREE")
        listed = self.client.get("/restaurants").json()
        self.assertEqual(listed[0]["plan"], "FREE")
        self.set_plan(self.rest["id"], "PRO")
        self.assertEqual(self.client.get("/restaurants").json()[0]["plan"], "PRO")

    def test_only_admin_can_change_plans(self) -> None:
        self.create_user_and_login("OWNER", "owner@example.com", [self.rest["id"]])
        response = self.client.put(f"/admin/restaurants/{self.rest['id']}/subscription", json={"plan": "BUSINESS"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.get(f"/admin/restaurants/{self.rest['id']}/subscription").status_code, 403)

    def test_set_plan_validates_input_and_restaurant(self) -> None:
        self.as_admin()
        self.assertEqual(self.client.put(f"/admin/restaurants/{self.rest['id']}/subscription",
                                         json={"plan": "GOLD"}).status_code, 422)
        self.assertEqual(self.client.put("/admin/restaurants/9999/subscription",
                                         json={"plan": "PRO"}).status_code, 404)

    def test_expired_subscription_falls_back_to_free(self) -> None:
        past = datetime.now(timezone.utc) - timedelta(days=1)
        result = self.set_plan(self.rest["id"], "BUSINESS", expires_at=past)
        self.assertEqual((result["plan"], result["stored_plan"], result["expired"]), ("FREE", "BUSINESS", True))
        self.create_user_and_login("OWNER", "owner@example.com", [self.rest["id"]])
        self.assertEqual(self.client.get(f"{self.base}/competitors/price-power").status_code, 403)
        self.as_admin()
        future = datetime.now(timezone.utc) + timedelta(days=30)
        self.assertEqual(self.set_plan(self.rest["id"], "PRO", expires_at=future)["plan"], "PRO")

    # ---- feature gates ---------------------------------------------------------------
    def test_free_plan_blocks_pro_features_with_structured_error(self) -> None:
        self.create_user_and_login("OWNER", "owner@example.com", [self.rest["id"]])
        for method, path, body in [
            ("get", "/competitors/price-power", None),
            ("get", "/competitors/strike-alerts", None),
            ("post", "/competitors/playbook", {}),
            ("post", "/competitors/gap/service/explain", None),
            ("post", "/chat", {"message": "How is service?"}),
        ]:
            response = getattr(self.client, method)(self.base + path, **({"json": body} if body is not None else {}))
            self.assertEqual(response.status_code, 403, f"{path}: {response.text}")
            detail = response.json()["detail"]
            self.assertEqual(detail["code"], "FEATURE_NOT_IN_PLAN")
            self.assertEqual(detail["current_plan"], "FREE")
            self.assertEqual(detail["required_plan"], "PRO")

    def test_free_plan_keeps_core_features(self) -> None:
        self.create_user_and_login("OWNER", "owner@example.com", [self.rest["id"]])
        self.assertEqual(self.client.get(f"{self.base}/competitors").status_code, 200)
        self.assertEqual(self.client.get(f"{self.base}/competitors/gap").status_code, 200)
        self.assertEqual(self.client.post(f"{self.base}/analyze").status_code, 200)

    def test_media_and_tts_are_pro_features_blocked_on_free(self) -> None:
        self.create_user_and_login("OWNER", "owner@example.com", [self.rest["id"]])
        media = self.client.post(f"{self.base}/competitors/playbook/media", json={
            "headline": "h", "overlay_text": "o", "image_prompt": "p"})
        self.assertEqual(media.status_code, 403, media.text)
        self.assertEqual(media.json()["detail"]["required_plan"], "PRO")
        tts = self.client.post(f"{self.base}/analyses/1/tts")
        self.assertEqual(tts.status_code, 403, tts.text)
        self.assertEqual(tts.json()["detail"]["required_plan"], "PRO")

    def test_pro_media_quota_is_five_per_month(self) -> None:
        self.assertEqual((PLAN_LIMITS["PRO"]["playbook_media"], PLAN_LIMITS["BUSINESS"]["playbook_media"]), (5, 3000))
        self.set_plan(self.rest["id"], "PRO")
        self.create_user_and_login("OWNER", "owner@example.com", [self.rest["id"]])
        body = {"headline": "h", "overlay_text": "o", "image_prompt": "p"}
        for _ in range(5):  # no image provider configured: 503, and failures never consume quota
            self.assertEqual(self.client.post(f"{self.base}/competitors/playbook/media", json=body).status_code, 503)
        self.assertEqual(self.usage("playbook_media"), 0)
        self.db.query(UsageRecord).filter_by(restaurant_id=self.rest["id"], metric="playbook_media",
                                             period=current_period()).update({"count": 5})
        self.db.commit()
        blocked = self.client.post(f"{self.base}/competitors/playbook/media", json=body)
        self.assertEqual(blocked.status_code, 429, blocked.text)
        self.assertEqual(blocked.json()["detail"]["limit"], 5)

    def test_upgrade_takes_effect_on_next_request(self) -> None:
        self.create_user_and_login("OWNER", "owner@example.com", [self.rest["id"]])
        owner_headers = dict(self.client.headers)
        self.assertEqual(self.client.get(f"{self.base}/competitors/strike-alerts").status_code, 403)
        self.set_plan(self.rest["id"], "PRO")
        self.client.headers.update(owner_headers)
        self.assertEqual(self.client.get(f"{self.base}/competitors/strike-alerts").status_code, 200)

    def test_plan_belongs_to_the_restaurant_not_the_user(self) -> None:
        other = self.restaurant(google_place_id="other-place", name="Other Bistro")
        self.set_plan(other["id"], "PRO")
        self.create_user_and_login("OWNER", "owner@example.com", [self.rest["id"], other["id"]])
        self.assertEqual(self.client.get(f"{self.base}/competitors/strike-alerts").status_code, 403)
        self.assertEqual(self.client.get(f"/restaurants/{other['id']}/competitors/strike-alerts").status_code, 200)

    def test_gate_does_not_leak_other_owners_restaurants_and_respects_roles(self) -> None:
        other = self.restaurant(google_place_id="other-place", name="Other Bistro")
        self.create_user_and_login("OWNER", "owner@example.com", [self.rest["id"]])
        self.assertEqual(self.client.get(f"/restaurants/{other['id']}/competitors/price-power").status_code, 404)
        self.assertEqual(self.client.get("/restaurants/9999/competitors/price-power").status_code, 404)
        self.create_user_and_login("ADMIN", "admin2@example.com")
        # Admins keep their existing role restrictions on market comparison.
        self.assertEqual(self.client.get(f"{self.base}/competitors/price-power").status_code, 403)

    # ---- entitlements endpoint -------------------------------------------------------
    def test_entitlements_endpoint_reports_features_quotas_and_capacity(self) -> None:
        self.set_plan(self.rest["id"], "PRO")
        self.create_user_and_login("OWNER", "owner@example.com", [self.rest["id"]])
        self.assertEqual(self.client.post(f"{self.base}/analyze").status_code, 200)
        data = self.client.get(f"{self.base}/entitlements").json()
        self.assertEqual(data["plan"], "PRO")
        features = {item["feature"]: item for item in data["features"]}
        self.assertTrue(features["competitor_playbook"]["enabled"])
        self.assertTrue(features["playbook_media"]["enabled"])
        self.assertTrue(features["tts"]["enabled"])
        self.assertEqual(data["price_usd_per_month"], 49)
        quotas = {item["metric"]: item for item in data["quotas"]}
        self.assertEqual((quotas["analyses"]["limit"], quotas["analyses"]["used"], quotas["analyses"]["remaining"]),
                         (300, 1, 299))
        self.assertEqual(quotas["playbook_media"]["limit"], 5)
        self.assertEqual(data["competitors"], {"limit": 15, "used": 0})
        roadmap = {item["feature"]: item for item in data["roadmap"]}
        self.assertEqual(len(roadmap), 8)
        self.assertEqual({item["status"] for item in roadmap.values()}, {"planned"})
        self.assertEqual(roadmap["audit_logging"]["planned_plan"], "BUSINESS")
        self.assertNotIn("audit_logging", features)

    def test_free_entitlements_show_price_and_locked_features(self) -> None:
        self.create_user_and_login("OWNER", "owner@example.com", [self.rest["id"]])
        data = self.client.get(f"{self.base}/entitlements").json()
        self.assertEqual((data["plan"], data["price_usd_per_month"]), ("FREE", 0))
        features = {item["feature"]: item for item in data["features"]}
        self.assertFalse(features["playbook_media"]["enabled"])
        self.assertEqual(features["playbook_media"]["required_plan"], "PRO")
        quotas = {item["metric"]: item for item in data["quotas"]}
        self.assertEqual(quotas["playbook_media"]["limit"], 0)
        self.assertEqual(data["competitors"]["limit"], 2)

    def test_plans_catalogue_is_public_and_matches_the_gates(self) -> None:
        self.client.headers.pop("Authorization")
        response = self.client.get("/plans")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        plans = {item["plan"]: item for item in data["plans"]}
        self.assertEqual([item["plan"] for item in data["plans"]], ["FREE", "PRO", "BUSINESS"])
        self.assertEqual([plans[name]["price_usd_per_month"] for name in plans], [0, 49, 149])
        self.assertEqual([plans[name]["competitor_limit"] for name in plans], [2, 15, None])
        included = {name: {f["feature"] for f in plan["features"] if f["included"]} for name, plan in plans.items()}
        self.assertLess(included["FREE"], included["PRO"])
        self.assertNotIn("playbook_media", included["FREE"])
        self.assertIn("playbook_media", included["PRO"])
        quota = {name: {q["metric"]: q["limit"] for q in plan["quotas"]} for name, plan in plans.items()}
        self.assertEqual((quota["FREE"]["analyses"], quota["PRO"]["analyses"], quota["BUSINESS"]["analyses"]),
                         (5, 300, None))
        self.assertEqual(quota["FREE"]["playbook_media"], 0)
        self.assertEqual(len(data["roadmap"]), 8)
        business = quota["BUSINESS"]
        self.assertEqual({k: v for k, v in business.items() if v is not None}, {"playbook_media": 3000})

    def test_business_has_unlimited_competitors(self) -> None:
        rivals = [self.restaurant(google_place_id=f"rival-{i}", name=f"Rival {i}") for i in range(4)]
        self.set_plan(self.rest["id"], "BUSINESS")
        self.create_user_and_login("OWNER", "owner@example.com", [self.rest["id"]])
        for rival in rivals:  # FREE would stop at 2
            response = self.client.put(f"{self.base}/competitors/{rival['id']}")
            self.assertEqual(response.status_code, 200, response.text)
        capacity = self.client.get(f"{self.base}/entitlements").json()["competitors"]
        self.assertEqual(capacity, {"limit": None, "used": 4})

    def test_entitlements_requires_access_to_the_restaurant(self) -> None:
        other = self.restaurant(google_place_id="other-place", name="Other Bistro")
        self.create_user_and_login("OWNER", "owner@example.com", [self.rest["id"]])
        self.assertEqual(self.client.get(f"/restaurants/{other['id']}/entitlements").status_code, 404)
        self.client.headers.pop("Authorization")
        self.assertEqual(self.client.get(f"{self.base}/entitlements").status_code, 401)

    # ---- quotas ----------------------------------------------------------------------
    def test_analysis_quota_counts_only_fresh_runs_and_blocks_at_limit(self) -> None:
        limit = PLAN_LIMITS["FREE"]["analyses"]
        self.create_user_and_login("OWNER", "owner@example.com", [self.rest["id"]])
        for _ in range(3):  # first call runs; the rest are cache hits and are refunded
            self.assertEqual(self.client.post(f"{self.base}/analyze").status_code, 200)
        self.assertEqual(self.usage("analyses"), 1)
        for _ in range(limit - 1):
            response = self.client.post(f"{self.base}/analyze", json={"force_refresh": True})
            self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.usage("analyses"), limit)
        blocked = self.client.post(f"{self.base}/analyze", json={"force_refresh": True})
        self.assertEqual(blocked.status_code, 429, blocked.text)
        detail = blocked.json()["detail"]
        self.assertEqual((detail["code"], detail["metric"], detail["limit"], detail["used"]),
                         ("QUOTA_EXCEEDED", "analyses", limit, limit))
        self.assertEqual(self.usage("analyses"), limit)
        self.assertEqual(self.client.get(f"{self.base}/analyses").status_code, 200)  # reading stays free

    def test_quota_is_tracked_per_restaurant_and_resets_each_month(self) -> None:
        other = self.restaurant(google_place_id="other-place", name="Other Bistro")
        self.review(other["id"])
        limit = PLAN_LIMITS["FREE"]["analyses"]
        self.create_user_and_login("OWNER", "owner@example.com", [self.rest["id"], other["id"]])
        for _ in range(limit):
            self.client.post(f"{self.base}/analyze", json={"force_refresh": True})
        self.assertEqual(self.client.post(f"{self.base}/analyze", json={"force_refresh": True}).status_code, 429)
        self.assertEqual(self.client.post(f"/restaurants/{other['id']}/analyze",
                                          json={"force_refresh": True}).status_code, 200)
        # A different month starts from zero.
        self.db.query(UsageRecord).filter_by(restaurant_id=self.rest["id"]).update({"period": "2000-01"})
        self.db.commit()
        self.assertEqual(self.client.post(f"{self.base}/analyze", json={"force_refresh": True}).status_code, 200)

    def test_unlimited_plan_still_records_usage(self) -> None:
        self.set_plan(self.rest["id"], "BUSINESS")
        self.create_user_and_login("OWNER", "owner@example.com", [self.rest["id"]])
        for _ in range(7):
            self.assertEqual(self.client.post(f"{self.base}/analyze", json={"force_refresh": True}).status_code, 200)
        self.assertEqual(self.usage("analyses"), 7)

    def test_failed_calls_do_not_consume_quota(self) -> None:
        self.set_plan(self.rest["id"], "PRO")
        self.create_user_and_login("OWNER", "owner@example.com", [self.rest["id"]])
        # No OpenAI/vector config in tests, so the playbook fails with 503 before producing anything.
        playbook = self.client.post(f"{self.base}/competitors/playbook", json={})
        self.assertIn(playbook.status_code, (422, 503), playbook.text)
        self.assertEqual(self.usage("playbook_refreshes"), 0)
        unknown = self.client.post(f"{self.base}/competitors/gap/not-a-criterion/explain")
        self.assertEqual(unknown.status_code, 404, unknown.text)
        self.assertEqual(self.usage("gap_explanations"), 0)

    # ---- competitor capacity ---------------------------------------------------------
    def test_competitor_capacity_follows_plan(self) -> None:
        rivals = [self.restaurant(google_place_id=f"rival-{i}", name=f"Rival {i}") for i in range(3)]
        self.create_user_and_login("OWNER", "owner@example.com", [self.rest["id"]])
        owner_headers = dict(self.client.headers)

        def select(rival: dict):
            self.client.headers.update(owner_headers)
            return self.client.put(f"{self.base}/competitors/{rival['id']}")

        self.assertEqual(select(rivals[0]).status_code, 200)
        self.assertEqual(select(rivals[1]).status_code, 200)
        self.assertEqual(select(rivals[0]).status_code, 200)  # re-selecting an existing one is not a new slot
        blocked = select(rivals[2])
        self.assertEqual(blocked.status_code, 403, blocked.text)
        self.assertEqual(blocked.json()["detail"]["code"], "COMPETITOR_LIMIT_REACHED")
        self.client.headers.update(owner_headers)
        self.assertEqual(self.client.delete(f"{self.base}/competitors/{rivals[1]['id']}").status_code, 200)
        self.assertEqual(select(rivals[2]).status_code, 200)  # a freed slot can be reused
        self.set_plan(self.rest["id"], "PRO")
        self.assertEqual(self.client.get(f"{self.base}/entitlements").json()["competitors"]["limit"], 15)


if __name__ == "__main__":
    unittest.main()
