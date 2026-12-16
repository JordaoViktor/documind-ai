"""Embedding provider interfaces and adapters."""

import hashlib
import importlib
import math
import re
from dataclasses import dataclass
from typing import Any, Protocol

from documind.settings import Settings

WORD_PATTERN = re.compile(r"\w+", re.UNICODE)


@dataclass(frozen=True, slots=True)
class EmbeddingMetadata:
    provider: str
    model: str
    revision: str
    dimension: int


class EmbeddingProvider(Protocol):
    @property
    def metadata(self) -> EmbeddingMetadata: ...

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class FakeEmbeddingProvider:
    """Deterministic hashed bag-of-words embeddings for CI and tests."""

    def __init__(self, dimension: int = 384) -> None:
        if dimension <= 0:
            raise ValueError("embedding dimension must be positive")
        self._dimension = dimension

    @property
    def metadata(self) -> EmbeddingMetadata:
        return EmbeddingMetadata(
            provider="fake",
            model="fake-hash-embedding",
            revision="1",
            dimension=self._dimension,
        )

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self._dimension
        tokens = WORD_PATTERN.findall(text.lower())
        if not tokens:
            tokens = [text.lower()]
        for token in tokens:
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            value = int.from_bytes(digest, "big")
            index = value % self._dimension
            sign = 1.0 if (value >> 63) & 1 == 0 else -1.0
            vector[index] += sign
        norm = math.sqrt(sum(component * component for component in vector))
        if norm == 0.0:
            return vector
        return [component / norm for component in vector]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


class SentenceTransformersEmbeddingProvider:
    """Lazy local Sentence Transformers adapter with model metadata."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._model: Any | None = None
        self._metadata = EmbeddingMetadata(
            provider="sentence_transformers",
            model=settings.embedding_model,
            revision=settings.embedding_revision,
            dimension=settings.embedding_dimension,
        )

    @property
    def metadata(self) -> EmbeddingMetadata:
        return self._metadata

    def _load_model(self) -> Any:
        if self._model is None:
            module = importlib.import_module("sentence_transformers")
            model_class = module.SentenceTransformer
            self._model = model_class(
                self._settings.embedding_model,
                revision=self._settings.embedding_revision,
            )
            actual = self._model.get_sentence_embedding_dimension()
            if actual != self._settings.embedding_dimension:
                msg = (
                    "Embedding model dimension does not match configured dimension: "
                    f"{actual} != {self._settings.embedding_dimension}"
                )
                raise ValueError(msg)
        return self._model

    def _encode(self, texts: list[str]) -> list[list[float]]:
        model = self._load_model()
        vectors = model.encode(
            texts,
            batch_size=self._settings.embedding_batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        result: list[list[float]] = []
        for vector in vectors:
            values = [float(value) for value in vector]
            if len(values) != self._settings.embedding_dimension:
                msg = "Embedding provider returned an unexpected vector dimension"
                raise ValueError(msg)
            result.append(values)
        return result

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        prefix = self._settings.embedding_document_prefix
        return self._encode([f"{prefix}{text}" for text in texts])

    def embed_query(self, text: str) -> list[float]:
        prefix = self._settings.embedding_query_prefix
        return self._encode([f"{prefix}{text}"])[0]


def create_embedding_provider(settings: Settings) -> EmbeddingProvider:
    if settings.embedding_provider == "fake":
        return FakeEmbeddingProvider(settings.embedding_dimension)
    return SentenceTransformersEmbeddingProvider(settings)
