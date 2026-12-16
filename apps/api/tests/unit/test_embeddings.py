"""Deterministic fake embedding provider tests."""

import math

from documind.infrastructure.embeddings import FakeEmbeddingProvider, create_embedding_provider
from documind.settings import Settings


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_fake_embeddings_are_deterministic_and_normalized() -> None:
    provider = FakeEmbeddingProvider(384)
    first = provider.embed_documents(["annual leave policy"])[0]
    second = provider.embed_query("annual leave policy")
    assert first == second
    assert len(first) == 384
    assert math.isclose(math.sqrt(sum(x * x for x in first)), 1.0, rel_tol=1e-9)
    assert provider.metadata.dimension == 384


def test_fake_embeddings_share_tokens_more_than_unrelated_text() -> None:
    provider = FakeEmbeddingProvider(384)
    query = provider.embed_query("annual leave days")
    related = provider.embed_documents(["employees receive annual leave days"])[0]
    unrelated = provider.embed_documents(["postgres redis queue worker"])[0]
    assert _cosine(query, related) > _cosine(query, unrelated)


def test_factory_selects_fake_provider() -> None:
    settings = Settings(embedding_provider="fake", embedding_dimension=384)
    provider = create_embedding_provider(settings)
    assert provider.metadata.provider == "fake"
    assert len(provider.embed_query("test")) == 384
