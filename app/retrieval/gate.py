"""The confidence gate: answer only when retrieval found something convincing.

The threshold is a number tuned on the dev split (see eval/gate_tuning.py). Cross-encoder
scores are raw logits, not probabilities, so there is no meaningful default to guess.
"""


def gate_passes(best_score: float | None, *, threshold: float) -> bool:
    """True when the best reranker score reaches the bar. No score (nothing retrieved) fails."""
    return best_score is not None and best_score >= threshold