"""Pure helpers for choosing the gate threshold. No database, no models.

Convention: every score here is a CONFIDENCE, higher = more likely answerable. A reranker
score is used as is. A dense cosine distance (lower = closer) must be passed as -distance.
A question that retrieved nothing has no score: pass -inf, it always abstains.

Decision rule (written down before any real numbers were seen, see the Phase 3 decision note):
  1. Only thresholds whose false-abstain rate on answerable dev questions is <= the budget.
  2. Among those, the highest abstention accuracy on unanswerable dev questions.
  3. Ties on abstention accuracy: the lowest false-abstain rate.
The reported numbers are in-sample (tuned and measured on the same dev questions), so they are
optimistic. The test split stays untouched until the end of the project.
"""

import math
from dataclasses import dataclass
from itertools import pairwise


@dataclass(frozen=True)
class ThresholdChoice:
    threshold: float
    abstention_accuracy: float  # share of unanswerable questions rejected (score < threshold)
    false_abstain_rate: float  # share of answerable questions wrongly rejected
    n_answerable: int
    n_unanswerable: int


def auc(answerable: list[float], unanswerable: list[float]) -> float:
    """Chance that a random answerable question scores higher than a random unanswerable one.

    1.0 = the signal separates them perfectly, 0.5 = no better than a coin, ties count half.
    """
    if not answerable or not unanswerable:
        raise ValueError("auc needs at least one answerable and one unanswerable score")
    wins = sum(1.0 if a > u else 0.5 if a == u else 0.0 for a in answerable for u in unanswerable)
    return wins / (len(answerable) * len(unanswerable))


def choose_threshold(
    answerable: list[float],
    unanswerable: list[float],
    *,
    max_false_abstain: float = 0.10,
) -> ThresholdChoice:
    if not answerable or not unanswerable:
        raise ValueError(
            "choose_threshold needs at least one answerable and one unanswerable score"
        )
    finite = sorted({s for s in [*answerable, *unanswerable] if math.isfinite(s)})
    if not finite:
        raise ValueError("no finite scores to place a threshold between")
    candidates = [finite[0] - 1.0]  # abstains on nothing finite
    candidates += [(lo + hi) / 2 for lo, hi in pairwise(finite)]
    candidates.append(finite[-1] + 1.0)  # abstains on everything

    allowed_wrong = math.floor(max_false_abstain * len(answerable) + 1e-9)
    scored = []
    for t in candidates:
        wrong = sum(1 for s in answerable if s < t)
        rejected = sum(1 for s in unanswerable if s < t)
        if wrong <= allowed_wrong:
            scored.append((rejected, -wrong, t))
    if not scored:
        raise ValueError("no threshold meets the false-abstain budget")

    rejected, neg_wrong, t = max(scored)  # most rejected, then fewest false abstains
    return ThresholdChoice(
        threshold=t,
        abstention_accuracy=rejected / len(unanswerable),
        false_abstain_rate=-neg_wrong / len(answerable),
        n_answerable=len(answerable),
        n_unanswerable=len(unanswerable),
    )
    
def pick_signal(auc_rerank: float, auc_dense: float, *, margin: float = 0.05) -> str:
    """Rule 1 of decision note 0004: use the dense signal only if it is clearly better.

    Within the margin we keep the reranker score, because the pipeline already computes it.
    The rounding keeps 0.85 - 0.80 from falling just under 0.05 through float error.
    """
    return "dense" if round(auc_dense - auc_rerank, 9) >= margin else "rerank"