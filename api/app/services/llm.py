"""LangChain integration layer: the single place where chat and embedding models are built.

Services never import a provider SDK directly. They ask this module for a chat model, an
embeddings model, or a ready-made structured-output chain, so the provider can be swapped
(or faked in tests) without touching business logic.
"""
from typing import Any, Dict, Optional, Type, TypeVar

from langchain_core.embeddings import Embeddings
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import SystemMessage
from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.runnables import Runnable
from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from pydantic import BaseModel

from app.config import settings

DEFAULT_CHAT_MODEL = "gpt-4o-mini"
# Passed explicitly so an empty OPENAI_BASE_URL env var (Docker Compose sets one) is never read by the SDK.
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"

SchemaT = TypeVar("SchemaT", bound=BaseModel)


def resolve_chat_model_name(model: Optional[str] = None) -> str:
    return model or settings.OPENAI_MODEL or DEFAULT_CHAT_MODEL


def _provider_kwargs() -> Dict[str, Any]:
    """Credentials and endpoint shared by chat and embedding models."""
    return {
        "api_key": settings.OPENAI_API_KEY,
        "base_url": settings.OPENAI_BASE_URL.strip() or DEFAULT_OPENAI_BASE_URL,
    }


def _embedding_kwargs() -> Dict[str, Any]:
    """Embedding credentials; fall back to the chat provider when no dedicated ones are set."""
    kwargs = _provider_kwargs()
    if settings.EMBEDDING_API_KEY.strip():
        kwargs["api_key"] = settings.EMBEDDING_API_KEY.strip()
        kwargs["base_url"] = DEFAULT_OPENAI_BASE_URL
    if settings.EMBEDDING_BASE_URL.strip():
        kwargs["base_url"] = settings.EMBEDDING_BASE_URL.strip()
    return kwargs


def get_chat_model(model: Optional[str] = None, temperature: float = 0.2) -> BaseChatModel:
    """Build the chat model used for analysis and explanations."""
    return ChatOpenAI(
        model=resolve_chat_model_name(model),
        temperature=temperature,
        **_provider_kwargs(),
    )


def get_embeddings_model(model: str) -> Embeddings:
    """Build the embeddings model used for semantic review search."""
    return OpenAIEmbeddings(
        model=model,
        # Send raw text as before; token-length checking would download tiktoken files at runtime.
        check_embedding_ctx_length=False,
        **_embedding_kwargs(),
    )


def build_structured_chain(
    system_prompt: str,
    schema: Type[SchemaT],
    model: Optional[str] = None,
    temperature: float = 0.2,
) -> Runnable:
    """Return `prompt | model (JSON mode) | Pydantic parser`, invoked with {"user_prompt": ...}.

    The parser validates the reply against `schema` and raises on malformed or invalid JSON,
    so callers keep their heuristic fallback by catching the exception.
    """
    prompt = ChatPromptTemplate.from_messages([
        # A message object is not templated, so braces in the system prompt are kept as-is.
        SystemMessage(content=system_prompt),
        ("human", "{user_prompt}"),
    ])
    chat_model = get_chat_model(model, temperature).bind(response_format={"type": "json_object"})
    return prompt | chat_model | PydanticOutputParser(pydantic_object=schema)


def build_function_calling_chain(
    system_prompt: str,
    schema: Type[SchemaT],
    model: Optional[str] = None,
    temperature: float = 0.2,
) -> Runnable:
    """Return `prompt | model.with_structured_output(schema, method="function_calling")`.

    Unlike JSON mode, the schema is sent to the model as a tool, so every required field must be
    filled in. Invoke with {"user_prompt": ...}; the result is a `schema` instance, or None if the
    model returned no parseable tool call (callers treat None as a failure).
    """
    prompt = ChatPromptTemplate.from_messages([
        SystemMessage(content=system_prompt),
        ("human", "{user_prompt}"),
    ])
    chat_model = get_chat_model(model, temperature)
    return prompt | chat_model.with_structured_output(schema, method="function_calling")


def build_conversational_chain(
    system_prompt: str,
    schema: Type[SchemaT],
    model: Optional[str] = None,
    temperature: float = 0.3,
) -> Runnable:
    """Like `build_structured_chain`, but with earlier chat turns between the system and the new message.

    Invoke with {"history": [HumanMessage | AIMessage, ...], "user_prompt": ...}. History messages are
    message objects, so their text (including braces) is never treated as a template.
    """
    prompt = ChatPromptTemplate.from_messages([
        SystemMessage(content=system_prompt),
        MessagesPlaceholder(variable_name="history"),
        ("human", "{user_prompt}"),
    ])
    chat_model = get_chat_model(model, temperature).bind(response_format={"type": "json_object"})
    return prompt | chat_model | PydanticOutputParser(pydantic_object=schema)
