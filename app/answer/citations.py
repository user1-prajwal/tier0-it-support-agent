"""Parse the model's JSON reply and check its citations. Pure code: no LLM, no database."""

import re

from pydantic import BaseModel, Field

_CITED_IN_TEXT = re.compile(r"\[(\d+)\]")


class AnswerDraft(BaseModel):
    """What the model must return. can_answer=False means 'the context does not answer this'."""

    can_answer: bool
    answer: str = ""
    citations: list[int] = Field(default_factory=list)


def parse_draft(text: str) -> AnswerDraft:
    """Take the first {...} block (models sometimes add prose or code fences) and validate it.

    Raises ValueError (pydantic's ValidationError is one) when there is no usable object.
    """
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("reply contains no JSON object")
    return AnswerDraft.model_validate_json(text[start : end + 1])


def validate_citations(draft: AnswerDraft, n_chunks: int) -> list[str]:
    """Return a list of problems. Empty list means the structure is valid.

    This proves the citations point at real, supplied sources. It cannot prove that a source
    actually supports a sentence; that is measured offline on a hand-labelled subset.
    """
    if not draft.can_answer:
        return []
    problems = []
    if not draft.answer.strip():
        problems.append("answer is empty")
    if not draft.citations:
        problems.append("can_answer is true but citations is empty")
    out_of_range = sorted({n for n in draft.citations if not 1 <= n <= n_chunks})
    if out_of_range:
        problems.append(f"citations {out_of_range} are outside 1..{n_chunks}")
    in_text = {int(n) for n in _CITED_IN_TEXT.findall(draft.answer)}
    stray = sorted(n for n in in_text if not 1 <= n <= n_chunks)
    if stray:
        problems.append(f"the answer text cites {stray}, outside 1..{n_chunks}")
    return problems