import base64
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

# Support invocation both from the repository root and from api/.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.models import Review
from app.services.playbook import clear_media_cache
from tests.support import BackendTestCase, settings

PASSWORD = "secure-test-password-123"


class PlaybookTestCase(BackendTestCase):
    def setUp(self) -> None:
        super().setUp()
        clear_media_cache()
        self.resources.enter_context(patch.object(settings, "MIN_REVIEWS_PER_CRITERION", 3))
        self.place_counter = 0
        self.review_counter = 0

    def place(self, name: str, user_rating_count: int = 100) -> dict:
        self.place_counter += 1
        return self.restaurant(
            google_place_id=f"pb-place-{self.place_counter}",
            name=name,
            user_rating_count=user_rating_count,
        )

    def add_reviews(self, restaurant_id: int, text: str, ratings: list[float]) -> list[int]:
        ids: list[int] = []
        now = datetime.now(timezone.utc)
        for rating in ratings:
            self.review_counter += 1
            rev = Review(
                restaurant_id=restaurant_id,
                author_name="Guest",
                rating=rating,
                text=text,
                published_at=now - timedelta(days=self.review_counter),
            )
            self.db.add(rev)
            self.db.flush()
            ids.append(rev.id)
        self.db.commit()
        return ids

    def create_account(self, role: str, email: str, restaurant_ids: list[int] | None = None) -> None:
        response = self.client.post("/admin/users", json={
            "email": email,
            "full_name": role.title(),
            "password": PASSWORD,
            "role": role,
            "restaurant_ids": restaurant_ids or [],
        })
        self.assertEqual(response.status_code, 201, response.text)

    def login_as(self, email: str) -> None:
        response = self.client.post("/auth/login", json={"email": email, "password": PASSWORD})
        self.assertEqual(response.status_code, 200, response.text)
        self.client.headers.update({"Authorization": f"Bearer {response.json()['access_token']}"})

    def _seed_attack_scenario(self) -> tuple[int, int, list[int], list[int]]:
        own = self.place("Sunbeam Bistro")
        rival = self.place("Harbor Grill")
        own_ids = self.add_reviews(own["id"], "Friday dinner wait was short and service was fast.", [5.0, 5.0, 4.5])
        rival_ids = self.add_reviews(rival["id"], "Waited 45 minutes on Friday night for drinks, terrible wait.", [2.0, 1.5, 2.0])
        self.select_competitors(own["id"], rival["id"])
        return own["id"], rival["id"], own_ids, rival_ids

    def _fake_search_reviews(self, own_ids: list[int], rival_ids: list[int]):
        def _search(db, query, restaurant_ids=None, **kwargs):
            target_ids = rival_ids if restaurant_ids and restaurant_ids[0] != own_ids[0] else own_ids
            # Match by restaurant_id ownership in DB.
            rows = db.query(Review).filter(Review.restaurant_id.in_(restaurant_ids or [])).all()
            return {"mode": "semantic", "results": [{"id": r.id} for r in rows]}
        return _search

    def _valid_llm_output(self, rival_id: int, own_ids: list[int], rival_ids: list[int]) -> MagicMock:
        out = MagicMock()
        out.model_dump.return_value = {
            "rival_weaknesses": [{
                "aspect": "wait_time",
                "competitor_id": rival_id,
                "competitor_name": "Harbor Grill",
                "score_gap": 2.0,
                "shift_or_dish_pattern": "Friday dinner",
                "summary": "Slow drinks during Friday dinner.",
                "cited_review_ids": [rival_ids[0]],
            }],
            "operational_moves": [{
                "title": "Add Friday Bar Runner",
                "target_aspect": "wait_time",
                "action": "Staff an extra runner 7-9 PM Friday.",
                "expected_impact": "Captures walk-in dinner overflow.",
            }],
            "marketing_assets": [{
                "channel": "SOCIAL_CAPTION",
                "headline": "Fast Friday Dinner",
                "body": "Walk in tonight for fast, friendly table service!",
                "overlay_text": "Tables Ready Fast",
                "image_prompt": "Warm restaurant dinner scene, golden hour, no text.",
                "cited_own_review_ids": [own_ids[0]],
            }],
        }
        return out

    def test_requires_ai_and_pinecone_configuration(self) -> None:
        own_id, _, _, _ = self._seed_attack_scenario()
        self.create_account("OWNER", "cfg@example.com", [own_id])
        self.login_as("cfg@example.com")

        with patch.object(settings, "OPENAI_API_KEY", ""), patch.object(settings, "PINECONE_API_KEY", ""):
            res = self.client.post(f"/restaurants/{own_id}/competitors/playbook", json={})
            self.assertEqual(res.status_code, 503, res.text)
            res_media = self.client.post(f"/restaurants/{own_id}/competitors/playbook/media", json={
                "channel": "SOCIAL_CAPTION",
                "headline": "Fast Dinner",
                "overlay_text": "Ready Now",
                "image_prompt": "Food photo",
            })
            self.assertEqual(res_media.status_code, 503, res_media.text)

    def test_playbook_llm_pinecone_cache_and_invalidation(self) -> None:
        own_id, rival_id, own_ids, rival_ids = self._seed_attack_scenario()
        self.create_account("OWNER", "owner@example.com", [own_id])
        self.login_as("owner@example.com")

        fake_chain = MagicMock()
        fake_chain.invoke.return_value = self._valid_llm_output(rival_id, own_ids, rival_ids)

        with patch.object(settings, "OPENAI_API_KEY", "test-key"), \
             patch.object(settings, "PINECONE_API_KEY", "pc-key"), \
             patch.object(settings, "PINECONE_INDEX_NAME", "idx"), \
             patch("app.services.playbook.search_reviews", side_effect=self._fake_search_reviews(own_ids, rival_ids)), \
             patch("app.services.playbook.build_function_calling_chain", return_value=fake_chain):
            res1 = self.client.post(f"/restaurants/{own_id}/competitors/playbook", json={"window_days": 60})
            self.assertEqual(res1.status_code, 200, res1.text)
            body1 = res1.json()
            self.assertFalse(body1["cached"])
            self.assertEqual(body1["model"], settings.OPENAI_MODEL)
            self.assertTrue(body1["rival_weaknesses"])
            self.assertTrue(body1["operational_moves"])
            self.assertTrue(body1["marketing_assets"])

            # Second call hits DB cache.
            res2 = self.client.post(f"/restaurants/{own_id}/competitors/playbook", json={"window_days": 60})
            self.assertEqual(res2.status_code, 200, res2.text)
            self.assertTrue(res2.json()["cached"])
            self.assertEqual(fake_chain.invoke.call_count, 1)

            # Adding a new review invalidates the cache.
            self.add_reviews(own_id, "Great fast service again!", [5.0])
            res3 = self.client.post(f"/restaurants/{own_id}/competitors/playbook", json={"window_days": 60})
            self.assertEqual(res3.status_code, 200, res3.text)
            self.assertFalse(res3.json()["cached"])

    def test_playbook_422_when_no_rival_reviews(self) -> None:
        own = self.place("Solo Cafe")
        self.create_account("OWNER", "solo@example.com", [own["id"]])
        self.login_as("solo@example.com")

        with patch.object(settings, "OPENAI_API_KEY", "test-key"), \
             patch.object(settings, "PINECONE_API_KEY", "pc-key"), \
             patch.object(settings, "PINECONE_INDEX_NAME", "idx"):
            res = self.client.post(f"/restaurants/{own['id']}/competitors/playbook", json={})
            self.assertEqual(res.status_code, 422, res.text)

    def test_playbook_rbac(self) -> None:
        own_id, rival_id, own_ids, rival_ids = self._seed_attack_scenario()
        self.create_account("OWNER", "owner@example.com", [own_id])
        self.create_account("ANALYST", "analyst@example.com", [])

        res_admin = self.client.post(f"/restaurants/{own_id}/competitors/playbook", json={})
        self.assertEqual(res_admin.status_code, 403)

        self.login_as("owner@example.com")
        res_other = self.client.post(f"/restaurants/{rival_id}/competitors/playbook", json={})
        self.assertEqual(res_other.status_code, 404)

        self.login_as("analyst@example.com")
        fake_chain = MagicMock()
        fake_chain.invoke.return_value = self._valid_llm_output(rival_id, own_ids, rival_ids)
        with patch.object(settings, "OPENAI_API_KEY", "test-key"), \
             patch.object(settings, "PINECONE_API_KEY", "pc-key"), \
             patch.object(settings, "PINECONE_INDEX_NAME", "idx"), \
             patch("app.services.playbook.search_reviews", side_effect=self._fake_search_reviews(own_ids, rival_ids)), \
             patch("app.services.playbook.build_function_calling_chain", return_value=fake_chain):
            res_analyst = self.client.post(f"/restaurants/{own_id}/competitors/playbook", json={})
            self.assertEqual(res_analyst.status_code, 200)

    def test_playbook_grounding_retry_and_fallback_when_rival_named(self) -> None:
        own_id, rival_id, own_ids, rival_ids = self._seed_attack_scenario()
        self.create_account("OWNER", "owner2@example.com", [own_id])
        self.login_as("owner2@example.com")

        bad_output = MagicMock()
        bad_output.model_dump.return_value = {
            "rival_weaknesses": [{
                "aspect": "wait_time",
                "competitor_id": rival_id,
                "competitor_name": "Harbor Grill",
                "score_gap": 2.0,
                "shift_or_dish_pattern": "Friday dinner",
                "summary": "Slow drinks",
                "cited_review_ids": [rival_ids[0]],
            }],
            "operational_moves": [{
                "title": "Add runner",
                "target_aspect": "wait_time",
                "action": "Staff bar",
                "expected_impact": "Faster tables",
            }],
            "marketing_assets": [{
                "channel": "SOCIAL_CAPTION",
                "headline": "Beat Harbor Grill tonight",
                "body": "Come to us instead of Harbor Grill!",
                "overlay_text": "Fast Service",
                "image_prompt": "Food photo",
                "cited_own_review_ids": [own_ids[0]],
            }],
        }
        fake_chain = MagicMock()
        fake_chain.invoke.return_value = bad_output

        with patch.object(settings, "OPENAI_API_KEY", "test-key"), \
             patch.object(settings, "PINECONE_API_KEY", "pc-key"), \
             patch.object(settings, "PINECONE_INDEX_NAME", "idx"), \
             patch("app.services.playbook.search_reviews", side_effect=self._fake_search_reviews(own_ids, rival_ids)), \
             patch("app.services.playbook.build_function_calling_chain", return_value=fake_chain):
            res = self.client.post(f"/restaurants/{own_id}/competitors/playbook", json={})
            self.assertEqual(res.status_code, 200, res.text)
            body = res.json()
            self.assertEqual(fake_chain.invoke.call_count, 2)
            self.assertEqual(body["model"], "heuristic-fallback")
            for asset in body["marketing_assets"]:
                self.assertNotIn("harbor grill", asset["body"].lower())

    def test_playbook_media_openai_png_and_svg_fallback(self) -> None:
        own_id, _, _, _ = self._seed_attack_scenario()
        self.create_account("OWNER", "media@example.com", [own_id])
        self.login_as("media@example.com")

        payload = {
            "channel": "SOCIAL_CAPTION",
            "headline": "Fast Friday Dinner",
            "overlay_text": "Tables Ready in 10m",
            "image_prompt": "Warm restaurant table photo",
            "quote_text": "Drinks arrived in under 10 minutes!",
            "aspect_ratio": "1:1",
        }
        # Upstream image error falls back to branded SVG quote card.
        failing_client = MagicMock()
        failing_client.__enter__.return_value.post.side_effect = RuntimeError("Image API error")
        with patch.object(settings, "OPENAI_API_KEY", "test-key"), \
             patch("app.services.playbook.httpx.Client", return_value=failing_client):
            res_svg = self.client.post(f"/restaurants/{own_id}/competitors/playbook/media", json=payload)
            self.assertEqual(res_svg.status_code, 200, res_svg.text)
            self.assertEqual(res_svg.headers["content-type"], "image/svg+xml")
            self.assertIn("Sunbeam Bistro", res_svg.text)

        clear_media_cache()
        fake_png = b"\x89PNG\r\n\x1a\nfake"
        fake_resp = MagicMock()
        fake_resp.json.return_value = {"data": [{"b64_json": base64.b64encode(fake_png).decode("ascii")}]}
        fake_resp.raise_for_status.return_value = None
        fake_client = MagicMock()
        fake_client.__enter__.return_value.post.return_value = fake_resp

        with patch.object(settings, "OPENAI_API_KEY", "test-key"), \
             patch("app.services.playbook.httpx.Client", return_value=fake_client):
            res_png = self.client.post(f"/restaurants/{own_id}/competitors/playbook/media", json=payload)
            self.assertEqual(res_png.status_code, 200, res_png.text)
            self.assertEqual(res_png.headers["content-type"], "image/png")
            self.assertEqual(res_png.content, fake_png)

    def test_playbook_tone_and_custom_prompt_customize_output_and_cache(self) -> None:
        own_id, rival_id, own_ids, rival_ids = self._seed_attack_scenario()
        self.create_account("OWNER", "tone@example.com", [own_id])
        self.login_as("tone@example.com")

        fake_chain = MagicMock()
        fake_chain.invoke.return_value = self._valid_llm_output(rival_id, own_ids, rival_ids)

        with patch.object(settings, "OPENAI_API_KEY", "test-key"), \
             patch.object(settings, "PINECONE_API_KEY", "pc-key"), \
             patch.object(settings, "PINECONE_INDEX_NAME", "idx"), \
             patch("app.services.playbook.search_reviews", side_effect=self._fake_search_reviews(own_ids, rival_ids)), \
             patch("app.services.playbook.build_function_calling_chain", return_value=fake_chain):
            res1 = self.client.post(f"/restaurants/{own_id}/competitors/playbook", json={
                "window_days": 60,
                "tone": "storytelling",
                "custom_prompt": "Highlight our family recipes and cozy Friday vibe.",
            })
            self.assertEqual(res1.status_code, 200, res1.text)
            self.assertFalse(res1.json()["cached"])
            prompt_sent = fake_chain.invoke.call_args[0][0]["user_prompt"]
            self.assertIn("OWNER_TONE: storytelling", prompt_sent)
            self.assertIn("Highlight our family recipes and cozy Friday vibe.", prompt_sent)

            # Changing tone or custom_prompt misses cache and regenerates.
            res2 = self.client.post(f"/restaurants/{own_id}/competitors/playbook", json={
                "window_days": 60,
                "tone": "celebratory",
                "custom_prompt": "Celebrate 5 years in the neighborhood.",
            })
            self.assertEqual(res2.status_code, 200, res2.text)
            self.assertFalse(res2.json()["cached"])
            self.assertEqual(fake_chain.invoke.call_count, 2)

    def test_custom_direction_is_a_brief_and_echoed_in_response(self) -> None:
        own_id, rival_id, own_ids, rival_ids = self._seed_attack_scenario()
        self.create_account("OWNER", "brief@example.com", [own_id])
        self.login_as("brief@example.com")

        fake_chain = MagicMock()
        fake_chain.invoke.return_value = self._valid_llm_output(rival_id, own_ids, rival_ids)
        with patch.object(settings, "OPENAI_API_KEY", "test-key"), \
             patch.object(settings, "PINECONE_API_KEY", "pc-key"), \
             patch.object(settings, "PINECONE_INDEX_NAME", "idx"), \
             patch("app.services.playbook.search_reviews", side_effect=self._fake_search_reviews(own_ids, rival_ids)), \
             patch("app.services.playbook.build_function_calling_chain", return_value=fake_chain) as build:
            res = self.client.post(f"/restaurants/{own_id}/competitors/playbook", json={
                "tone": "playful",
                "custom_prompt": "Lunar New Year family feast",
            })
            self.assertEqual(res.status_code, 200, res.text)
            body = res.json()
            self.assertEqual(body["tone"], "playful")
            self.assertEqual(body["custom_prompt"], "Lunar New Year family feast")
            system_prompt = build.call_args[0][0]
            self.assertNotIn("<custom_direction>, <rival_quotes>", system_prompt)
            self.assertIn("creative brief", system_prompt)
            user_prompt = fake_chain.invoke.call_args[0][0]["user_prompt"]
            self.assertIn("TONE_GUIDE: light, witty", user_prompt)
            self.assertIn("REQUIREMENT: Every marketing asset", user_prompt)

            cached = self.client.post(f"/restaurants/{own_id}/competitors/playbook", json={
                "tone": "playful",
                "custom_prompt": "Lunar New Year family feast",
            }).json()
            self.assertTrue(cached["cached"])
            self.assertEqual(cached["custom_prompt"], "Lunar New Year family feast")

    def test_rule_based_fallback_applies_tone_and_direction(self) -> None:
        own_id, _, _, _ = self._seed_attack_scenario()
        self.create_account("OWNER", "fallback@example.com", [own_id])
        self.login_as("fallback@example.com")

        def request(tone: str, prompt: str | None) -> dict:
            res = self.client.post(f"/restaurants/{own_id}/competitors/playbook", json={
                "tone": tone,
                "custom_prompt": prompt,
            })
            self.assertEqual(res.status_code, 200, res.text)
            return res.json()

        with patch.object(settings, "OPENAI_API_KEY", "test-key"), \
             patch.object(settings, "PINECONE_API_KEY", "pc-key"), \
             patch.object(settings, "PINECONE_INDEX_NAME", "idx"), \
             patch("app.services.playbook.search_reviews", side_effect=RuntimeError("pinecone down")):
            plain = request("hospitality", None)
            themed = request("celebratory", "Valentine's date night, better than Harbor Grill")

        self.assertEqual(themed["model"], "heuristic-no-vector")
        self.assertNotEqual(plain["marketing_assets"][0]["headline"], themed["marketing_assets"][0]["headline"])
        for asset in themed["marketing_assets"]:
            self.assertIn("Valentine's date night", asset["body"])
            self.assertIn("Valentine's date night", asset["image_prompt"])
            self.assertNotIn("harbor grill", (asset["body"] + asset["image_prompt"]).lower())
            self.assertNotIn("better than", asset["body"].lower())
        self.assertIn("Valentine's date night", themed["operational_moves"][0]["action"])

    def test_media_prompt_and_svg_reflect_tone_and_direction(self) -> None:
        own_id, _, _, _ = self._seed_attack_scenario()
        self.create_account("OWNER", "media2@example.com", [own_id])
        self.login_as("media2@example.com")
        payload = {
            "channel": "SOCIAL_CAPTION",
            "headline": "Fast Friday Dinner",
            "overlay_text": "Tables Ready",
            "image_prompt": "Warm restaurant table photo",
            "tone": "value_focused",
            "custom_prompt": "Rainy day comfort soups",
        }
        failing_client = MagicMock()
        failing_client.__enter__.return_value.post.side_effect = RuntimeError("Image API error")
        with patch.object(settings, "OPENAI_API_KEY", "test-key"), \
             patch("app.services.playbook.httpx.Client", return_value=failing_client):
            res = self.client.post(f"/restaurants/{own_id}/competitors/playbook/media", json=payload)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertIn("#34D399", res.text)
        sent = failing_client.__enter__.return_value.post.call_args.kwargs["json"]["prompt"]
        self.assertIn("Rainy day comfort soups", sent)
        self.assertIn("clear value", sent)
