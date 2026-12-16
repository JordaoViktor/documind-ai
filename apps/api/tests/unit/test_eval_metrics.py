"""Retrieval and latency metric helper tests."""

from documind.evaluation.metrics import average, percentile, recall_at_k, reciprocal_rank


def test_recall_and_mrr() -> None:
    flags = [False, True, False]
    assert recall_at_k(flags) == 1.0
    assert recall_at_k([False, False]) == 0.0
    assert reciprocal_rank(flags) == 0.5
    assert reciprocal_rank([False, False]) == 0.0


def test_average_and_percentile() -> None:
    assert average([]) == 0.0
    assert average([1.0, 3.0]) == 2.0
    assert percentile([10, 20, 30], 0.5) == 20.0
    assert percentile([10, 20, 30], 0.95) == 29.0
    assert percentile([42], 0.5) == 42.0
