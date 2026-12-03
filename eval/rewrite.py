"""Query-rewrite experiment: the frozen prompt and the pure rules (decision 0006, addendum A).

Nothing here is wired into the application. If the experiment says "build", the rewrite step
is built in a later step and validated again; this file only decides whether that is worth it.
"""

REWRITE_SYSTEM = (
    "You rewrite an IT-support question into one short search query for a company knowledge "
    "base. Keep every specific name, product, error code and number from the question. "
    "Replace vague or figurative wording with the plain technical terms an IT policy document "
    "would use. Do not answer the question. Do not add facts that are not in the question. "
    "Reply with the search query only, on a single line."
)
MAX_QUERY_CHARS = 300
MIN_RESCUED = 2  # decision 0006, rule 3


def clean_rewrite(reply: str | None, original: str) -> tuple[str, bool]:
    """The first non-empty line of the reply without quotes, or the original if there is none.

    The bool says whether a rewrite was really used, so a failed rewrite is visible in the table
    instead of silently looking like "the rewrite changed nothing".
    """
    for line in (reply or "").splitlines():
        query = line.strip().strip("\"'`").strip()
        if query:
            return query[:MAX_QUERY_CHARS], True
    return original, False


def rule_verdict(rescued: int, new_wrong: int) -> tuple[bool, str]:
    """Rule 3 of decision 0006: enough rescues AND no previously correct abstention lost."""
    problems = []
    if rescued < MIN_RESCUED:
        problems.append(f"only {rescued} rescued, the rule needs at least {MIN_RESCUED}")
    if new_wrong:
        problems.append(f"{new_wrong} previously correct abstention(s) became answers")
    if problems:
        return False, "; ".join(problems)
    return True, f"{rescued} rescued and no new wrong answer"


def tally(rows: list[dict]) -> dict[str, list[str]]:
    """Group the per-question rows by what the rewrite changed (ids only)."""
    def ids(keep) -> list[str]:
        return [r["id"] for r in rows if keep(r)]

    return {
        "rescued": ids(lambda r: r["answerable"] and r["gold_hit"]),
        "answered_elsewhere": ids(
            lambda r: r["answerable"] and r["outcome"] == "answered" and not r["gold_hit"]
        ),
        "new_wrong": ids(
            lambda r: not r["answerable"]
            and r["baseline_verdict"] == "correct_abstain"
            and r["outcome"] == "answered"
        ),
        "fixed": ids(
            lambda r: not r["answerable"]
            and r["baseline_verdict"] == "wrong_answer"
            and r["outcome"] != "answered"
        ),
    }