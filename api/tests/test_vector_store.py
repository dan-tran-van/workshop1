from datetime import datetime, timezone
import sys
import unittest
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import text

# Support invocation both from the repository root and from api/.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.support import BackendTestCase, settings
from app.database import Base
from app.models import Review
from backfill_embeddings import backfill_embeddings
from app.services.vector_store import (
    ensure_restaurant_embeddings,
    drop_legacy_sql_embedding_table,
    migrate_legacy_sql_embeddings,
    rank_restaurants_by_embedding_similarity,
    search_similar_reviews,
    store_review_embedding,
)


class VectorStoreTestCase(BackendTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.pinecone = self.fake_pinecone
        self.restaurant_a = self.restaurant(google_place_id="vector-place-a", name="Place A")
        self.restaurant_b = self.restaurant(google_place_id="vector-place-b", name="Place B")

    def test_sql_schema_does_not_create_vector_embedding_table(self) -> None:
        self.assertNotIn("review_embeddings", Base.metadata.tables)

    def test_upsert_and_cosine_retrieval_are_persisted_and_ranked(self) -> None:
        first = self.review(self.restaurant_a["id"], text="Great food")
        second = self.review(self.restaurant_a["id"], text="Slow service")
        unrelated = self.review(self.restaurant_b["id"], text="Good ambience")

        stored = store_review_embedding(self.db, first["id"], [1, 0], "test-model")
        store_review_embedding(self.db, first["id"], [0.8, 0.2], "test-model")
        store_review_embedding(self.db, second["id"], [0, 1], "test-model")
        store_review_embedding(self.db, unrelated["id"], [1, 0], "another-model")

        self.assertEqual(len(self.pinecone.vectors), 3)
        self.assertEqual(stored.dimensions, 2)
        results = search_similar_reviews(self.db, [1, 0], "test-model", limit=5)

        self.assertEqual([item.review.id for item in results], [first["id"], second["id"]])
        self.assertAlmostEqual(results[0].similarity, 0.8 / (0.8**2 + 0.2**2) ** 0.5)
        self.assertAlmostEqual(results[1].similarity, 0.0)

    def test_retrieval_can_be_scoped_thresholded_and_ignores_stale_text(self) -> None:
        own = self.review(self.restaurant_a["id"], text="Fresh dishes")
        other = self.review(self.restaurant_b["id"], text="Fresh dishes nearby")
        store_review_embedding(self.db, own["id"], [1, 0], "test-model")
        store_review_embedding(self.db, other["id"], [0.7, 0.3], "test-model")

        scoped = search_similar_reviews(self.db, [1, 0], "test-model", restaurant_ids=[self.restaurant_b["id"]])
        self.assertEqual([item.review.id for item in scoped], [other["id"]])
        self.assertGreater(scoped[0].similarity, 0.8)
        filtered = search_similar_reviews(
            self.db, [1, 0], "test-model", restaurant_ids=[self.restaurant_b["id"]], min_similarity=0.95
        )
        self.assertEqual(filtered, [])

        self.db.query(Review).filter_by(id=own["id"]).update({"text": "Updated review text"})
        self.db.commit()
        results = search_similar_reviews(self.db, [1, 0], "test-model", restaurant_ids=[self.restaurant_a["id"]])
        self.assertEqual(results, [])

    def test_reindex_repairs_stale_restaurant_metadata_before_scoped_search(self) -> None:
        moved = self.review(self.restaurant_a["id"], text="Moved review")
        store_review_embedding(self.db, moved["id"], [1, 0], "test-model")
        self.db.query(Review).filter_by(id=moved["id"]).update(
            {"restaurant_id": self.restaurant_b["id"]}
        )
        self.db.commit()

        self.assertEqual(
            search_similar_reviews(
                self.db, [1, 0], "test-model", restaurant_ids=[self.restaurant_a["id"]]
            ),
            [],
        )
        with patch.object(settings, "OPENAI_API_KEY", "test-key"), patch(
            "app.services.vector_store.embed_texts",
            return_value=[[1, 0]],
        ):
            self.assertEqual(
                ensure_restaurant_embeddings(
                    self.db, [self.restaurant_b["id"]], model="test-model"
                ),
                1,
            )

        results = search_similar_reviews(
            self.db, [1, 0], "test-model", restaurant_ids=[self.restaurant_b["id"]]
        )
        self.assertEqual([item.review.id for item in results], [moved["id"]])

    def test_invalid_vectors_and_search_arguments_are_rejected(self) -> None:
        review = self.review(self.restaurant_a["id"])
        for vector in ([], [0.0, 0.0], [1.0, float("nan")], [True, 1.0]):
            with self.subTest(vector=vector), self.assertRaises(ValueError):
                store_review_embedding(self.db, review["id"], vector, "test-model")

        store_review_embedding(self.db, review["id"], [1, 0], "test-model")
        with self.assertRaises(ValueError):
            search_similar_reviews(self.db, [1, 0], "test-model", limit=0)
        with self.assertRaises(ValueError):
            search_similar_reviews(self.db, [1, 0], "test-model", min_similarity=1.1)
        with self.assertRaises(ValueError):
            store_review_embedding(self.db, review["id"], [1, 0, 0], "test-model")

    def test_restaurant_centroid_similarity_and_ensure_embeddings(self) -> None:
        r1 = self.review(self.restaurant_a["id"], text="Great ramen")
        r2 = self.review(self.restaurant_b["id"], text="Rich broth")
        c = self.restaurant(google_place_id="vector-place-c", name="Place C")
        r3 = self.review(c["id"], text="Sweet pastries")

        # Without an OpenAI key, ensure_restaurant_embeddings is a safe no-op.
        with patch.object(settings, "OPENAI_API_KEY", ""):
            self.assertEqual(ensure_restaurant_embeddings(self.db, [self.restaurant_a["id"]]), 0)

        # With API key, only missing/stale reviews are embedded.
        with patch.object(settings, "OPENAI_API_KEY", "test-key"), patch(
            "app.services.vector_store.embed_texts",
            side_effect=[[[1.0, 0.0]], [[0.9, 0.1], [0.0, 1.0]]],
        ) as mocked_embed:
            self.assertEqual(ensure_restaurant_embeddings(self.db, [self.restaurant_a["id"]], model="test-model"), 1)
            self.assertEqual(ensure_restaurant_embeddings(self.db, [self.restaurant_a["id"]], model="test-model"), 0)
            self.assertEqual(
                ensure_restaurant_embeddings(
                    self.db, [self.restaurant_b["id"], c["id"]], model="test-model"
                ),
                2,
            )
            self.assertEqual(mocked_embed.call_count, 2)

        scores = rank_restaurants_by_embedding_similarity(
            self.db, self.restaurant_a["id"], [self.restaurant_b["id"], c["id"]], model="test-model"
        )
        self.assertGreater(scores[self.restaurant_b["id"]], 0.99)
        self.assertAlmostEqual(scores[c["id"]], 0.0)

        # Stale review text excludes the outdated embedding from centroid ranking.
        self.db.query(Review).filter_by(id=r2["id"]).update({"text": "Changed text"})
        self.db.commit()
        updated_scores = rank_restaurants_by_embedding_similarity(
            self.db, self.restaurant_a["id"], [self.restaurant_b["id"], c["id"]], model="test-model"
        )
        self.assertNotIn(self.restaurant_b["id"], updated_scores)
        self.assertIn(c["id"], updated_scores)

    def test_backfill_embeddings_script_handles_missing_key_and_targets(self) -> None:
        rev_a = self.review(self.restaurant_a["id"], text="Crispy duck")
        rev_b = self.review(self.restaurant_b["id"], text="Matcha latte")

        with patch.object(settings, "PINECONE_API_KEY", ""):
            with self.assertRaises(RuntimeError):
                backfill_embeddings(self.db)

        # Backfill only a specific review ID.
        with patch.object(settings, "OPENAI_API_KEY", "test-key"), patch(
            "app.services.vector_store.embed_texts",
            return_value=[[1.0, 0.0]],
        ):
            self.assertEqual(backfill_embeddings(self.db, review_ids=[rev_a["id"]], model="test-model"), 1)
        self.assertEqual(len(self.pinecone.vectors), 1)

        # Backfill a restaurant + review ID together (already-indexed review is skipped).
        with patch.object(settings, "OPENAI_API_KEY", "test-key"), patch(
            "app.services.vector_store.embed_texts",
            return_value=[[0.0, 1.0]],
        ):
            self.assertEqual(
                backfill_embeddings(
                    self.db,
                    restaurant_ids=[self.restaurant_b["id"]],
                    review_ids=[rev_a["id"], rev_b["id"]],
                    model="test-model",
                ),
                1,
            )
        self.assertEqual(len(self.pinecone.vectors), 2)

    def test_legacy_sql_vectors_are_migrated_without_copying_review_text(self) -> None:
        review = self.review(self.restaurant_a["id"], text="Legacy review")
        vector = [0.6, 0.8]
        content_hash = hashlib.sha256(b"Legacy review").hexdigest()
        self.db.execute(text(
            "CREATE TABLE review_embeddings "
            "(review_id INTEGER, model TEXT, embedding JSON, content_hash TEXT)"
        ))
        self.db.execute(
            text(
                "INSERT INTO review_embeddings (review_id, model, embedding, content_hash) "
                "VALUES (:review_id, :model, :embedding, :content_hash)"
            ),
            {
                "review_id": review["id"],
                "model": "test-model",
                "embedding": json.dumps(vector),
                "content_hash": content_hash,
            },
        )
        self.db.commit()

        self.assertEqual(migrate_legacy_sql_embeddings(self.db), 1)
        stored = self.pinecone.vectors["test-model:%s" % review["id"]]
        self.assertEqual(stored["values"], vector)
        self.assertEqual(
            set(stored["metadata"]),
            {
                "review_id",
                "restaurant_id",
                "model",
                "content_hash",
                "rating",
                "source",
                "published_at_ts",
                "aspects",
            },
        )
        self.assertNotIn("text", stored["metadata"])

    def test_metadata_indexing_and_pinecone_filtering(self) -> None:
        r_google_low = self.review(
            self.restaurant_a["id"],
            rating=2.0,
            text="Slow service and rude staff",
            external_review_id="ext-google-1",
            published_at="2026-01-15T12:00:00Z",
        )
        r_manual_high = self.review(
            self.restaurant_a["id"],
            rating=5.0,
            text="Delicious food and great flavor",
            published_at="2026-03-10T12:00:00Z",
        )
        store_review_embedding(self.db, r_google_low["id"], [1.0, 0.0], "test-model")
        store_review_embedding(self.db, r_manual_high["id"], [0.9, 0.1], "test-model")

        stored_google = self.pinecone.vectors[f"test-model:{r_google_low['id']}"]["metadata"]
        self.assertEqual(stored_google["rating"], 2.0)
        self.assertEqual(stored_google["source"], "google")
        self.assertEqual(stored_google["aspects"], ["service", "wait_time"])
        self.assertEqual(
            stored_google["published_at_ts"],
            int(datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc).timestamp()),
        )

        by_rating = search_similar_reviews(
            self.db, [1.0, 0.0], "test-model", min_rating=4.0, max_rating=5.0
        )
        self.assertEqual([item.review.id for item in by_rating], [r_manual_high["id"]])

        by_source = search_similar_reviews(
            self.db, [1.0, 0.0], "test-model", source="google"
        )
        self.assertEqual([item.review.id for item in by_source], [r_google_low["id"]])

        by_date = search_similar_reviews(
            self.db,
            [1.0, 0.0],
            "test-model",
            published_after=datetime(2026, 2, 1, tzinfo=timezone.utc),
            published_before=datetime(2026, 4, 1, tzinfo=timezone.utc),
        )
        self.assertEqual([item.review.id for item in by_date], [r_manual_high["id"]])

        by_aspect = search_similar_reviews(
            self.db, [1.0, 0.0], "test-model", aspects=["service"]
        )
        self.assertEqual([item.review.id for item in by_aspect], [r_google_low["id"]])

    def test_invalid_metadata_filters_are_rejected(self) -> None:
        review = self.review(self.restaurant_a["id"])
        store_review_embedding(self.db, review["id"], [1.0, 0.0], "test-model")
        for kwargs in (
            {"min_rating": 0.5},
            {"max_rating": 5.5},
            {"min_rating": 4.0, "max_rating": 2.0},
            {"source": "yelp"},
            {
                "published_after": datetime(2026, 5, 1, tzinfo=timezone.utc),
                "published_before": datetime(2026, 1, 1, tzinfo=timezone.utc),
            },
            {"aspects": ["unknown_aspect"]},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                search_similar_reviews(self.db, [1.0, 0.0], "test-model", **kwargs)

    def test_legacy_migration_skips_stale_content_and_is_idempotent(self) -> None:
        review = self.review(self.restaurant_a["id"], text="Updated text")
        stale_hash = hashlib.sha256(b"Old text").hexdigest()
        self.db.execute(text(
            "CREATE TABLE review_embeddings "
            "(review_id INTEGER, model TEXT, embedding JSON, content_hash TEXT)"
        ))
        self.db.execute(
            text(
                "INSERT INTO review_embeddings (review_id, model, embedding, content_hash) "
                "VALUES (:review_id, :model, :embedding, :content_hash)"
            ),
            {
                "review_id": review["id"],
                "model": "test-model",
                "embedding": json.dumps([1.0, 0.0]),
                "content_hash": stale_hash,
            },
        )
        self.db.commit()

        self.assertEqual(migrate_legacy_sql_embeddings(self.db), 0)
        self.assertEqual(self.pinecone.vectors, {})

    def test_legacy_sql_table_is_dropped_only_after_pinecone_coverage(self) -> None:
        review = self.review(self.restaurant_a["id"], text="Ready for migration")
        self.db.execute(text(
            "CREATE TABLE review_embeddings "
            "(review_id INTEGER, model TEXT, embedding JSON, content_hash TEXT)"
        ))
        self.db.commit()

        with self.assertRaises(RuntimeError):
            drop_legacy_sql_embedding_table(self.db)
        self.assertTrue(self.db.get_bind().dialect.has_table(self.db.connection(), "review_embeddings"))

        store_review_embedding(self.db, review["id"], [1.0, 0.0], settings.OPENAI_EMBEDDING_MODEL)
        self.assertTrue(drop_legacy_sql_embedding_table(self.db))
        self.assertFalse(self.db.get_bind().dialect.has_table(self.db.connection(), "review_embeddings"))


class ReviewSearchApiTestCase(BackendTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.restaurant_a = self.restaurant(google_place_id="search-place-a", name="Ramen Spot")
        self.restaurant_b = self.restaurant(google_place_id="search-place-b", name="Bistro B")
        self.rev_cold = self.review(self.restaurant_a["id"], text="The dish arrived stone cold")
        self.rev_wait = self.review(self.restaurant_a["id"], text="We had a long wait for seating")
        self.rev_other = self.review(self.restaurant_b["id"], text="Ice cold beer and cold food")

    def test_semantic_search_ranks_by_similarity_and_respects_filters(self) -> None:
        model = settings.OPENAI_EMBEDDING_MODEL
        store_review_embedding(self.db, self.rev_cold["id"], [0.95, 0.05], model)
        store_review_embedding(self.db, self.rev_wait["id"], [0.0, 1.0], model)
        store_review_embedding(self.db, self.rev_other["id"], [0.85, 0.15], model)

        with patch("app.services.vector_store.embed_texts", return_value=[[1.0, 0.0]]):
            response = self.client.get(
                "/reviews/search",
                params={"q": "cold food", "restaurant_id": self.restaurant_a["id"], "min_similarity": 0.5},
            )

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["mode"], "semantic")
        self.assertEqual(body["model"], model)
        self.assertEqual([item["id"] for item in body["results"]], [self.rev_cold["id"]])
        self.assertEqual(body["results"][0]["restaurant_name"], "Ramen Spot")
        self.assertEqual(body["results"][0]["match_type"], "semantic")
        self.assertGreater(body["results"][0]["similarity"], 0.99)

    def test_search_falls_back_to_keyword_like_when_embeddings_unavailable(self) -> None:
        with patch("app.services.vector_store.embed_texts", return_value=[]):
            response = self.client.get("/reviews/search", params={"q": "stone cold"})

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["mode"], "keyword_fallback")
        self.assertIsNone(body["model"])
        self.assertEqual([item["id"] for item in body["results"]], [self.rev_cold["id"]])
        self.assertEqual(body["results"][0]["match_type"], "keyword")
        self.assertIsNone(body["results"][0]["similarity"])

    def test_search_does_not_embed_when_pinecone_is_not_configured(self) -> None:
        with patch.object(settings, "OPENAI_API_KEY", "test-key"), patch.object(
            settings, "PINECONE_API_KEY", ""
        ), patch("app.services.vector_store.embed_texts") as embed:
            response = self.client.get("/reviews/search", params={"q": "stone cold"})

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["mode"], "keyword_fallback")
        embed.assert_not_called()

    def test_owner_search_is_scoped_to_assigned_restaurants(self) -> None:
        create_res = self.client.post(
            "/admin/users",
            json={
                "email": "search-owner@example.com",
                "full_name": "Search Owner",
                "password": "secure-test-password-123",
                "role": "OWNER",
                "restaurant_ids": [self.restaurant_a["id"]],
            },
        )
        self.assertEqual(create_res.status_code, 201, create_res.text)
        login_res = self.client.post(
            "/auth/login",
            json={"email": "search-owner@example.com", "password": "secure-test-password-123"},
        )
        self.assertEqual(login_res.status_code, 200, login_res.text)
        self.client.headers.update({"Authorization": f"Bearer {login_res.json()['access_token']}"})

        with patch("app.services.vector_store.embed_texts", return_value=[]):
            scoped = self.client.get("/reviews/search", params={"q": "cold"})
            forbidden = self.client.get(
                "/reviews/search",
                params={"q": "cold", "restaurant_id": self.restaurant_b["id"]},
            )

        self.assertEqual(scoped.status_code, 200, scoped.text)
        self.assertEqual([item["id"] for item in scoped.json()["results"]], [self.rev_cold["id"]])
        self.assertEqual(forbidden.status_code, 404)

    def test_search_endpoint_applies_metadata_filters_in_semantic_and_keyword_modes(self) -> None:
        rev_google_bad = self.review(
            self.restaurant_a["id"],
            rating=1.0,
            text="Cold food and slow service at dinner",
            external_review_id="google-filter-1",
            published_at="2026-01-10T10:00:00Z",
        )
        rev_manual_good = self.review(
            self.restaurant_a["id"],
            rating=5.0,
            text="Cold brew coffee and great food",
            published_at="2026-03-10T10:00:00Z",
        )
        model = settings.OPENAI_EMBEDDING_MODEL
        store_review_embedding(self.db, rev_google_bad["id"], [0.95, 0.05], model)
        store_review_embedding(self.db, rev_manual_good["id"], [0.9, 0.1], model)

        with patch.object(settings, "OPENAI_API_KEY", "test-key"), patch(
            "app.services.vector_store.embed_texts",
            return_value=[[1.0, 0.0]],
        ):
            semantic_filtered = self.client.get(
                "/reviews/search",
                params={
                    "q": "cold food",
                    "max_rating": 2.0,
                    "source": "google",
                    "aspect": ["service"],
                    "published_after": "2026-01-01T00:00:00Z",
                    "published_before": "2026-02-01T00:00:00Z",
                },
            )

        self.assertEqual(semantic_filtered.status_code, 200, semantic_filtered.text)
        self.assertEqual(semantic_filtered.json()["mode"], "semantic")
        self.assertEqual(
            [item["id"] for item in semantic_filtered.json()["results"]],
            [rev_google_bad["id"]],
        )

        with patch("app.services.vector_store.embed_texts", return_value=[]):
            keyword_filtered = self.client.get(
                "/reviews/search",
                params={
                    "q": "cold",
                    "min_rating": 4.0,
                    "source": "manual",
                    "aspect": ["food"],
                    "published_after": "2026-03-01T00:00:00Z",
                },
            )

        self.assertEqual(keyword_filtered.status_code, 200, keyword_filtered.text)
        self.assertEqual(keyword_filtered.json()["mode"], "keyword_fallback")
        self.assertEqual(
            [item["id"] for item in keyword_filtered.json()["results"]],
            [rev_manual_good["id"]],
        )

        invalid_rating = self.client.get(
            "/reviews/search", params={"q": "cold", "min_rating": 4.0, "max_rating": 2.0}
        )
        self.assertEqual(invalid_rating.status_code, 422)

        invalid_dates = self.client.get(
            "/reviews/search",
            params={
                "q": "cold",
                "published_after": "2026-04-01T00:00:00Z",
                "published_before": "2026-01-01T00:00:00Z",
            },
        )
        self.assertEqual(invalid_dates.status_code, 422)


if __name__ == "__main__":
    unittest.main()
