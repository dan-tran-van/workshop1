"""LangChain integration layer: chain wiring, structured parsing, and embeddings."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

# Support invocation both from the repository root and from api/.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.support import RecordingChatModel, settings
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import AIMessage, HumanMessage
from app.schemas import AnalysisResultPayload
from app.services.chat import ChatLLMOutput
from app.services.competitors import GapExplanationLLMOutput
from app.services.llm import DEFAULT_OPENAI_BASE_URL, build_conversational_chain, build_structured_chain, get_chat_model, get_embeddings_model
from app.services.vector_store import embed_texts


class StructuredChainTestCase(unittest.TestCase):
    def run_chain(self, schema, reply: str, system_prompt: str = "Answer in JSON.", user_prompt: str = "Go"):
        completion = Mock(return_value=reply)
        with patch("app.services.llm.ChatOpenAI", side_effect=lambda **kwargs: RecordingChatModel(completion=completion)) as constructor:
            result = build_structured_chain(system_prompt, schema, model="test-model", temperature=0.1).invoke({"user_prompt": user_prompt})
        return result, completion, constructor

    def test_chain_sends_system_and_user_messages_in_json_mode(self) -> None:
        reply = json.dumps({"explanation": "Food is better.", "evidence_review_ids": [1, 2]})
        result, completion, constructor = self.run_chain(
            GapExplanationLLMOutput, reply,
            system_prompt='Return {"explanation": ...} only.',
            user_prompt='Quotes: [{"review_id": 1}]',
        )

        self.assertEqual(result, GapExplanationLLMOutput(explanation="Food is better.", evidence_review_ids=[1, 2]))
        self.assertEqual(constructor.call_args.kwargs["model"], "test-model")
        self.assertEqual(constructor.call_args.kwargs["temperature"], 0.1)
        call = completion.call_args.kwargs
        self.assertEqual(call["response_format"], {"type": "json_object"})
        # Braces in either prompt reach the model verbatim instead of being treated as template variables.
        self.assertEqual(call["messages"], [
            {"role": "system", "content": 'Return {"explanation": ...} only.'},
            {"role": "human", "content": 'Quotes: [{"review_id": 1}]'},
        ])

    def test_chain_accepts_json_wrapped_in_markdown_fence(self) -> None:
        reply = "```json\n" + json.dumps({"explanation": "Ok.", "evidence_review_ids": [3]}) + "\n```"
        result, _, _ = self.run_chain(GapExplanationLLMOutput, reply)
        self.assertEqual(result.evidence_review_ids, [3])

    def test_chain_rejects_invalid_or_coerced_output(self) -> None:
        cases = {
            "not JSON": "{oops",
            "missing field": json.dumps({"explanation": "Ok."}),
            "string id": json.dumps({"explanation": "Ok.", "evidence_review_ids": ["3"]}),
            "invalid enum": json.dumps({"overall_sentiment": "GREAT", "summary": "x", "estimated_rating_trend": "STABLE"}),
        }
        for label, reply in cases.items():
            schema = AnalysisResultPayload if label == "invalid enum" else GapExplanationLLMOutput
            with self.subTest(case=label), self.assertRaises(OutputParserException):
                self.run_chain(schema, reply)

    def test_provider_error_propagates_for_caller_fallback(self) -> None:
        completion = Mock(side_effect=RuntimeError("provider down"))
        with patch("app.services.llm.ChatOpenAI", side_effect=lambda **kwargs: RecordingChatModel(completion=completion)):
            chain = build_structured_chain("sys", GapExplanationLLMOutput)
            with self.assertRaises(RuntimeError):
                chain.invoke({"user_prompt": "Go"})

    def test_model_factories_use_configured_key_and_defaults(self) -> None:
        with patch.object(settings, "OPENAI_API_KEY", "test-only-key"), patch.object(settings, "OPENAI_MODEL", "configured-model"), \
                patch.object(settings, "OPENAI_BASE_URL", ""), patch.object(settings, "EMBEDDING_API_KEY", ""), \
                patch.object(settings, "EMBEDDING_BASE_URL", ""), \
                patch("app.services.llm.ChatOpenAI") as chat, patch("app.services.llm.OpenAIEmbeddings") as embeddings:
            get_chat_model()
            get_embeddings_model("embed-model")

        self.assertEqual(chat.call_args.kwargs, {
            "model": "configured-model",
            "temperature": 0.2,
            "api_key": "test-only-key",
            "base_url": DEFAULT_OPENAI_BASE_URL,
        })
        self.assertEqual(embeddings.call_args.kwargs["model"], "embed-model")
        self.assertFalse(embeddings.call_args.kwargs["check_embedding_ctx_length"])
        self.assertEqual(embeddings.call_args.kwargs["base_url"], DEFAULT_OPENAI_BASE_URL)

    def test_model_factories_use_custom_base_url_when_configured(self) -> None:
        gateway = "https://gateway.example.test/v1"
        with patch.object(settings, "OPENAI_API_KEY", "test-only-key"), patch.object(settings, "OPENAI_BASE_URL", f" {gateway} "), \
                patch.object(settings, "EMBEDDING_API_KEY", ""), patch.object(settings, "EMBEDDING_BASE_URL", ""), \
                patch("app.services.llm.ChatOpenAI") as chat, patch("app.services.llm.OpenAIEmbeddings") as embeddings:
            get_chat_model("gateway-model")
            get_embeddings_model("embed-model")

        self.assertEqual(chat.call_args.kwargs["base_url"], gateway)
        self.assertEqual(embeddings.call_args.kwargs["base_url"], gateway)

    def test_embeddings_use_dedicated_credentials_while_chat_keeps_gateway(self) -> None:
        with patch.object(settings, "OPENAI_API_KEY", "chat-key"), patch.object(settings, "OPENAI_BASE_URL", "https://gateway.example.test/v1"), \
                patch.object(settings, "EMBEDDING_API_KEY", " embed-key "), patch.object(settings, "EMBEDDING_BASE_URL", ""), \
                patch("app.services.llm.ChatOpenAI") as chat, patch("app.services.llm.OpenAIEmbeddings") as embeddings:
            get_chat_model()
            get_embeddings_model("embed-model")

        self.assertEqual(chat.call_args.kwargs["api_key"], "chat-key")
        self.assertEqual(chat.call_args.kwargs["base_url"], "https://gateway.example.test/v1")
        self.assertEqual(embeddings.call_args.kwargs["api_key"], "embed-key")
        self.assertEqual(embeddings.call_args.kwargs["base_url"], DEFAULT_OPENAI_BASE_URL)

    def test_conversational_chain_includes_history_verbatim_in_json_mode(self) -> None:
        reply = json.dumps({"answer": "Focus on {wait_time} first.", "cited_review_ids": [4]})
        completion = Mock(return_value=reply)
        history = [
            HumanMessage(content="What about {food}?"),
            AIMessage(content="Food scores {high} across reviews."),
        ]
        with patch("app.services.llm.ChatOpenAI", side_effect=lambda **kwargs: RecordingChatModel(completion=completion)) as constructor:
            result = build_conversational_chain(
                'Return {"answer": ..., "cited_review_ids": ...}.',
                ChatLLMOutput,
                model="chat-model",
                temperature=0.3,
            ).invoke({"history": history, "user_prompt": 'Quotes: [{"review_id": 4}]'})

        self.assertEqual(result, ChatLLMOutput(answer="Focus on {wait_time} first.", cited_review_ids=[4]))
        self.assertEqual(constructor.call_args.kwargs["model"], "chat-model")
        self.assertEqual(constructor.call_args.kwargs["temperature"], 0.3)
        call = completion.call_args.kwargs
        self.assertEqual(call["response_format"], {"type": "json_object"})
        self.assertEqual(call["messages"], [
            {"role": "system", "content": 'Return {"answer": ..., "cited_review_ids": ...}.'},
            {"role": "human", "content": "What about {food}?"},
            {"role": "ai", "content": "Food scores {high} across reviews."},
            {"role": "human", "content": 'Quotes: [{"review_id": 4}]'},
        ])


class EmbedTextsTestCase(unittest.TestCase):
    def test_returns_validated_vectors_from_langchain_embeddings(self) -> None:
        with patch.object(settings, "OPENAI_API_KEY", "test-only-key"), patch("app.services.llm.OpenAIEmbeddings") as embeddings:
            embeddings.return_value.embed_documents.return_value = [[0.1, 0.2], [0.3, 0.4]]
            vectors = embed_texts([" ramen ", "pho"], model="embed-model")

        self.assertEqual(vectors, [[0.1, 0.2], [0.3, 0.4]])
        embeddings.return_value.embed_documents.assert_called_once_with(["ramen", "pho"])

    def test_missing_key_skips_provider(self) -> None:
        with patch.object(settings, "OPENAI_API_KEY", ""), patch("app.services.llm.OpenAIEmbeddings") as embeddings:
            self.assertEqual(embed_texts(["ramen"]), [])
        embeddings.assert_not_called()

    def test_provider_failure_or_count_mismatch_returns_empty(self) -> None:
        for label, configure in {
            "error": lambda mock: setattr(mock.return_value.embed_documents, "side_effect", RuntimeError("down")),
            "count mismatch": lambda mock: setattr(mock.return_value.embed_documents, "return_value", [[0.1]]),
        }.items():
            with self.subTest(case=label), patch.object(settings, "OPENAI_API_KEY", "test-only-key"), \
                    patch("app.services.llm.OpenAIEmbeddings") as embeddings:
                configure(embeddings)
                self.assertEqual(embed_texts(["ramen", "pho"], model="embed-model"), [])


if __name__ == "__main__":
    unittest.main()
