"""Gemini and Mock embedding service for Phase 4.8 True Hybrid RAG."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
import hashlib
import logging
import math
import time
from typing import Literal

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.config import Settings, settings as default_settings

logger = logging.getLogger(__name__)

EmbeddingTaskType = Literal[
    "RETRIEVAL_DOCUMENT",
    "RETRIEVAL_QUERY",
    "SEMANTIC_SIMILARITY",
    "CLASSIFICATION",
    "CLUSTERING",
]


class EmbeddingError(Exception):
    """Base exception for embedding generation failures."""


class EmbeddingQuotaError(EmbeddingError):
    """Raised when the embedding provider encounters 429 or quota exhaustion."""


class EmbeddingDimensionError(EmbeddingError):
    """Raised when provider returns vectors with mismatched or invalid dimensionality."""


class EmbeddingService(ABC):
    """Contract for text embedding generation across providers."""

    @abstractmethod
    def embed_texts(
        self,
        texts: Sequence[str],
        *,
        task_type: EmbeddingTaskType = "RETRIEVAL_DOCUMENT",
        title: str | None = None,
    ) -> list[list[float]]:
        """Generate dense embedding vectors for input texts."""

    @abstractmethod
    def embed_query(self, query: str) -> list[float]:
        """Generate a dense embedding vector for a retrieval query."""


def _validate_vector(vec: Sequence[float], expected_dim: int) -> list[float]:
    if len(vec) != expected_dim:
        raise EmbeddingDimensionError(
            f"Expected embedding dimension {expected_dim}, got {len(vec)}."
        )
    out: list[float] = []
    for val in vec:
        f = float(val)
        if not math.isfinite(f):
            raise EmbeddingDimensionError(f"Encountered non-finite vector component: {f}")
        out.append(f)
    return out


class MockEmbeddingService(EmbeddingService):
    """Deterministic, seedable mock embedding service for offline and regression tests."""

    provider_name: str = "mock"
    model_name: str = "mock-deterministic"

    def __init__(self, dimensions: int = 768) -> None:
        self.dimensions = dimensions

    def _deterministic_vector(self, text: str, prefix: str = "") -> list[float]:
        combined = f"{prefix}:{text}".encode("utf-8")
        h = hashlib.sha256(combined).digest()
        raw = []
        for i in range(self.dimensions):
            byte_val = h[i % len(h)]
            # Deterministic float in [-1.0, 1.0]
            val = ((byte_val ^ (i & 0xFF)) / 128.0) - 1.0
            raw.append(val)
        # Normalize to unit sphere for cosine similarity
        norm = math.sqrt(sum(x * x for x in raw)) or 1.0
        return [round(x / norm, 6) for x in raw]

    def embed_texts(
        self,
        texts: Sequence[str],
        *,
        task_type: EmbeddingTaskType = "RETRIEVAL_DOCUMENT",
        title: str | None = None,
    ) -> list[list[float]]:
        prefix = f"{task_type}:{title or ''}"
        return [_validate_vector(self._deterministic_vector(t, prefix), self.dimensions) for t in texts]

    def embed_query(self, query: str) -> list[float]:
        return _validate_vector(
            self._deterministic_vector(query, prefix="RETRIEVAL_QUERY:"),
            self.dimensions,
        )


class GeminiEmbeddingService(EmbeddingService):
    """Production Gemini embedding service using google-genai SDK."""

    provider_name: str = "gemini"

    def __init__(self, app_settings: Settings = default_settings) -> None:
        self.app_settings = app_settings
        self.model_name = app_settings.ai_embedding_model
        self.dimensions = app_settings.ai_embedding_dimensions
        self.timeout = app_settings.ai_embedding_timeout_seconds
        self.max_retries = app_settings.ai_embedding_max_retries

        raw_key = (app_settings.gemini_api_key or "").strip()
        if not raw_key or raw_key == "replace-with-gemini-api-key":
            raise EmbeddingError("Valid GEMINI_API_KEY is required for GeminiEmbeddingService.")

        self._client = genai.Client(api_key=raw_key)

    def _call_with_retry(self, texts: Sequence[str], task_type: EmbeddingTaskType, title: str | None):
        if not texts:
            return []

        config = types.EmbedContentConfig(
            task_type=task_type,
            title=title,
            output_dimensionality=self.dimensions,
        )

        attempts = 0
        backoff = 0.5
        while True:
            attempts += 1
            try:
                # google-genai embed_content supports single string or list of strings
                resp = self._client.models.embed_content(
                    model=self.model_name,
                    contents=list(texts),
                    config=config,
                )
                embeddings = resp.embeddings or []
                vectors: list[list[float]] = []
                for emb in embeddings:
                    vals = emb.values or []
                    vectors.append(_validate_vector(vals, self.dimensions))
                return vectors
            except genai_errors.APIError as exc:
                status_code = getattr(exc, "code", None)
                if status_code == 429:
                    if attempts > self.max_retries:
                        logger.warning("Gemini embedding quota exhausted (429).")
                        raise EmbeddingQuotaError(f"Gemini embedding quota exhausted: {exc}") from exc
                    time.sleep(backoff)
                    backoff *= 2
                    continue
                if attempts > self.max_retries:
                    raise EmbeddingError(f"Gemini embedding API call failed: {exc}") from exc
                time.sleep(backoff)
                backoff *= 2
            except Exception as exc:
                if isinstance(exc, (EmbeddingDimensionError, EmbeddingQuotaError)):
                    raise
                if attempts > self.max_retries:
                    raise EmbeddingError(f"Embedding request failed: {exc}") from exc
                time.sleep(backoff)
                backoff *= 2

    def embed_texts(
        self,
        texts: Sequence[str],
        *,
        task_type: EmbeddingTaskType = "RETRIEVAL_DOCUMENT",
        title: str | None = None,
    ) -> list[list[float]]:
        if not texts:
            return []
        # Batch in chunks of 50 to avoid request body limits
        batch_size = 50
        all_vectors: list[list[float]] = []
        for i in range(0, len(texts), batch_size):
            slice_texts = texts[i : i + batch_size]
            batch_vectors = self._call_with_retry(slice_texts, task_type, title)
            all_vectors.extend(batch_vectors)
        return all_vectors

    def embed_query(self, query: str) -> list[float]:
        res = self._call_with_retry([query], task_type="RETRIEVAL_QUERY", title=None)
        if not res:
            raise EmbeddingError("No embedding vector returned for query.")
        return res[0]


def get_embedding_service(
    app_settings: Settings = default_settings,
    *,
    force_mock: bool = False,
) -> EmbeddingService:
    """Factory creating the appropriate EmbeddingService based on explicit settings.

    Never silently falls back to MockEmbeddingService on configuration or API errors.
    """
    if force_mock or app_settings.ai_embedding_provider == "mock":
        return MockEmbeddingService(dimensions=app_settings.ai_embedding_dimensions)

    return GeminiEmbeddingService(app_settings)
