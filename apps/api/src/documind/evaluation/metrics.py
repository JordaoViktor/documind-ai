"""Pure retrieval and latency metric helpers."""

from collections.abc import Sequence


def recall_at_k(relevant_flags: Sequence[bool]) -> float:
    return 1.0 if any(relevant_flags) else 0.0


def reciprocal_rank(relevant_flags: Sequence[bool]) -> float:
    for index, is_relevant in enumerate(relevant_flags, start=1):
        if is_relevant:
            return 1.0 / index
    return 0.0


def average(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)


def percentile(values: Sequence[int], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    position = (len(ordered) - 1) * p
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight
