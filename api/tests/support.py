"""Isolated fixtures and network guards; application behavior is unchanged."""

from contextlib import ExitStack, contextmanager
from copy import deepcopy
from datetime import datetime
import json
import math
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Any
import unittest
from unittest.mock import Mock, patch

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

# Set test configuration BEFORE importing the app. Never read developer keys.
with patch.dict(os.environ, {
    "DATABASE_URL": "sqlite://", "OPENAI_API_KEY": "", "OPENAI_BASE_URL": "", "GOOGLE_PLACES_API_KEY": "",
    "HUGGINGFACE_API_TOKEN": "",
    "TTS_BASE_URL": "",
    "CORS_ORIGINS": '["http://localhost:5173"]',
}):
    from app.main import app

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.config import settings
from app.database import Base, get_db
from app.models import Analysis, CompetitorSelection, Restaurant, User
from app.services.auth import create_access_token, hash_password
from app.services.tts import clear_tts_cache


class FakePineconeIndex:
    def __init__(self) -> None:
        self.vectors = {}

    def upsert(self, vectors, namespace):
        for vector in vectors:
            dimensions = len(vector["values"])
            if self.vectors and any(
                len(existing["values"]) != dimensions for existing in self.vectors.values()
            ):
                raise ValueError("Vector dimension mismatch")
            self.vectors[vector["id"]] = {
                "values": list(vector["values"]),
                "metadata": dict(vector["metadata"]),
            }

    def fetch(self, ids, namespace):
        return SimpleNamespace(
            vectors={
                vector_id: SimpleNamespace(
                    id=vector_id,
                    values=self.vectors[vector_id]["values"],
                    metadata=self.vectors[vector_id]["metadata"],
                )
                for vector_id in ids
                if vector_id in self.vectors
            }
        )

    @staticmethod
    def _matches_filter(metadata: dict[str, Any], filter_spec: dict[str, Any]) -> bool:
        for field, condition in filter_spec.items():
            value = metadata.get(field)
            if isinstance(condition, dict):
                if "$eq" in condition and value != condition["$eq"]:
                    return False
                if "$in" in condition:
                    allowed = condition["$in"]
                    if isinstance(value, list):
                        if not any(item in allowed for item in value):
                            return False
                    elif value not in allowed:
                        return False
                if "$gte" in condition and (value is None or value < condition["$gte"]):
                    return False
                if "$lte" in condition and (value is None or value > condition["$lte"]):
                    return False
            elif value != condition:
                return False
        return True

    def query(self, vector, top_k, filter, include_metadata, include_values, namespace):
        matches = []
        for vector_id, stored in self.vectors.items():
            metadata = stored["metadata"]
            if filter and not self._matches_filter(metadata, filter):
                continue
            values = stored["values"]
            if len(values) != len(vector):
                continue
            norm = math.sqrt(sum(item * item for item in vector))
            stored_norm = math.sqrt(sum(item * item for item in values))
            score = sum(left * right for left, right in zip(vector, values)) / (norm * stored_norm)
            matches.append(SimpleNamespace(id=vector_id, score=score, metadata=metadata))
        matches.sort(key=lambda item: (-item.score, item.id))
        return SimpleNamespace(matches=matches[:top_k])


EXPECTED_ANALYSIS = {
    "overall_sentiment": "MIXED",
    "summary": "Guests enjoy the food but report slow service.",
    "estimated_rating_trend": "STABLE",
    "aspect_breakdown": [
        {"aspect": "food", "sentiment": "POSITIVE", "score": 5.0,
         "summary": "Delicious food.", "highlights": ["Great food"]},
        {"aspect": "service", "sentiment": "NEGATIVE", "score": 2.0,
         "summary": "Slow service.", "highlights": ["Long wait"]},
    ],
    "prioritized_improvements": [
        {"priority": "HIGH", "aspect": "service", "issue": "Long waits",
         "recommended_action": "Add a server at peak hours.", "expected_impact": "Shorter waits"},
    ],
    "strengths_to_keep": [
        {"aspect": "food", "strength": "Fresh dishes", "marketing_tip": "Show the seasonal menu."},
    ],
}


class RecordingChatModel(BaseChatModel):
    """LangChain chat model double: forwards each call to a Mock that returns the reply text.

    The Mock receives `messages` as role/content dicts plus any bound kwargs, so tests can
    inspect prompts, count calls, or set `side_effect` to simulate provider failures.
    """

    completion: Any

    @property
    def _llm_type(self) -> str:
        return "recording-fake"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        content = self.completion(
            messages=[{"role": message.type, "content": message.content} for message in messages],
            **kwargs,
        )
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=content))])


class BackendTestCase(unittest.TestCase):
    """Every test owns a temporary SQLite file and request-scoped DB sessions."""

    # Feature-gating is covered by test_feature_gating.py. Every other suite exercises features, so
    # restaurants behave as this plan by default; set to None to use real subscription rows.
    fixture_plan: str | None = "BUSINESS"

    def setUp(self) -> None:
        self.resources = ExitStack()
        self.addCleanup(self.resources.close)
        if self.fixture_plan is not None:
            fixed_plan = self.fixture_plan
            self.resources.enter_context(patch.object(Restaurant, "plan", property(lambda _self: fixed_plan)))
        folder = self.resources.enter_context(TemporaryDirectory(prefix="restaurant-tests-"))
        self.database_path = Path(folder) / "test.sqlite"
        self.engine = create_engine(f"sqlite:///{self.database_path.as_posix()}", connect_args={"check_same_thread": False})
        self.resources.callback(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(bind=self.engine, autoflush=False)
        self.db = self.resources.enter_context(self.session_factory())

        def override_db():
            with self.session_factory() as session:
                yield session

        previous = app.dependency_overrides.copy()
        self.resources.callback(lambda: (app.dependency_overrides.clear(), app.dependency_overrides.update(previous)))
        app.dependency_overrides[get_db] = override_db
        self.resources.enter_context(patch("app.main.engine", self.engine))
        self.resources.enter_context(patch.object(settings, "OPENAI_API_KEY", ""))
        self.resources.enter_context(patch.object(settings, "OPENAI_BASE_URL", ""))
        self.fake_pinecone = FakePineconeIndex()
        self.resources.enter_context(patch.object(settings, "PINECONE_API_KEY", "test-pinecone-key"))
        self.resources.enter_context(patch.object(settings, "PINECONE_INDEX_NAME", "test-index"))
        self.resources.enter_context(patch.object(settings, "PINECONE_NAMESPACE", "test-namespace"))
        self.resources.enter_context(
            patch("app.services.vector_store._get_index", return_value=self.fake_pinecone)
        )
        self.resources.enter_context(patch.object(settings, "GOOGLE_PLACES_API_KEY", ""))
        self.resources.enter_context(patch.object(settings, "HUGGINGFACE_API_TOKEN", ""))
        self.resources.enter_context(patch.object(settings, "TTS_BASE_URL", ""))
        clear_tts_cache()
        self.unmocked_requests: list[str] = []

        def deny_provider(*args, **kwargs):
            self.unmocked_requests.append("unmocked provider call")
            raise AssertionError("External providers must be mocked in tests")

        self.openai_guard = self.resources.enter_context(patch("app.services.llm.ChatOpenAI", side_effect=deny_provider))
        self.embeddings_guard = self.resources.enter_context(patch("app.services.llm.OpenAIEmbeddings", side_effect=deny_provider))
        self.resources.enter_context(patch("openai.OpenAI", side_effect=deny_provider))
        self.google_guard = self.resources.enter_context(patch("app.services.sync.httpx.get", side_effect=deny_provider))
        self.hf_guard = self.resources.enter_context(patch("app.services.tts.httpx.post", side_effect=deny_provider))
        original_connect = socket.socket.connect
        original_connect_ex = socket.socket.connect_ex
        original_create_connection = socket.create_connection
        original_getaddrinfo = socket.getaddrinfo

        def check_address(address) -> None:
            # Loopback is needed for Windows event-loop plumbing. TestClient uses ASGI.
            if isinstance(address, tuple) and address[0] not in {"localhost", "127.0.0.1", "::1"}:
                self.unmocked_requests.append("external socket connection")
                raise AssertionError("External network connections are disabled in tests")

        def guarded_connect(sock, address):
            check_address(address)
            return original_connect(sock, address)

        def guarded_connect_ex(sock, address):
            check_address(address)
            return original_connect_ex(sock, address)

        def guarded_create_connection(address, *args, **kwargs):
            check_address(address)
            return original_create_connection(address, *args, **kwargs)

        def guarded_getaddrinfo(host, port, *args, **kwargs):
            check_address((host, port))
            return original_getaddrinfo(host, port, *args, **kwargs)

        self.resources.enter_context(patch("socket.socket.connect", guarded_connect))
        self.resources.enter_context(patch("socket.socket.connect_ex", guarded_connect_ex))
        self.resources.enter_context(patch("socket.create_connection", guarded_create_connection))
        self.resources.enter_context(patch("socket.getaddrinfo", guarded_getaddrinfo))
        self.client = self.resources.enter_context(TestClient(app, raise_server_exceptions=False))
        admin = User(
            email="admin@example.com",
            full_name="Test Administrator",
            password_hash=hash_password("test-admin-password-123"),
            role="ADMIN",
            is_active=True,
        )
        self.db.add(admin)
        self.db.commit()
        self.db.refresh(admin)
        self.client.headers.update({"Authorization": f"Bearer {create_access_token(admin)}"})
        self.assertEqual(self.db.query(Restaurant).count(), 0)

    def tearDown(self) -> None:
        self.assertEqual(self.unmocked_requests, [], "A real external request was attempted")

    def restaurant(self, **overrides) -> dict:
        payload = {"google_place_id": "test-place", "name": "Cedar Kitchen",
                   "address": "25 Market Street", "google_rating": 4.0, "user_rating_count": 0}
        payload.update(overrides)
        response = self.client.post("/restaurants", json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def review_payload(self, restaurant_id: int, **overrides) -> dict:
        payload = {"restaurant_id": restaurant_id, "author_name": "Test Guest", "rating": 4.0,
                   "text": "Fresh food and friendly service", "published_at": "2020-01-02T12:00:00Z"}
        payload.update(overrides)
        return payload

    def review(self, restaurant_id: int, **overrides) -> dict:
        response = self.client.post(f"/restaurants/{restaurant_id}/reviews", json=self.review_payload(restaurant_id, **overrides))
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def select_competitors(self, restaurant_id: int, *competitor_ids: int) -> None:
        """Add competitors to a restaurant's competitive set, as an owner would."""
        for competitor_id in competitor_ids:
            self.db.add(CompetitorSelection(restaurant_id=restaurant_id, competitor_id=competitor_id, status="MANUAL"))
        self.db.commit()

    def target(self, **overrides) -> dict:
        payload = {"target_type": "place_id", "value": "test-google-place", "language_code": "en", "is_active": True}
        payload.update(overrides)
        response = self.client.post("/sync/targets", json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def analysis_row(self, restaurant_id: int, created_at: datetime) -> Analysis:
        row = Analysis(restaurant_id=restaurant_id, overall_sentiment="MIXED", result_json=deepcopy(EXPECTED_ANALYSIS),
                       review_count=0, model="test-model", created_at=created_at)
        self.db.add(row)
        self.db.commit()
        return row

    @contextmanager
    def openai_response(self, content=None):
        """Exercise the real LangChain chains with a fake chat model that replies with `content`."""
        if content is None:
            content = json.dumps(EXPECTED_ANALYSIS)
        completion = Mock(return_value=content)
        with patch.object(settings, "OPENAI_API_KEY", "test-only-not-a-real-key"), \
                patch("app.services.llm.ChatOpenAI", side_effect=lambda **kwargs: RecordingChatModel(completion=completion)), \
                patch("app.services.llm.OpenAIEmbeddings") as embeddings:
            # No embedding provider in these tests: semantic lookups degrade to lexical matching.
            embeddings.return_value.embed_documents.return_value = []
            yield completion
