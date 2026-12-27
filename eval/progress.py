"""Saved results and the once-only test split (decision 0011).

Each finished result is written to eval/.progress/ at once, so a later attempt asks only the
questions that are still degraded or errored.
"""

import json
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

PROGRESS_DIR = Path("eval/.progress")


def save_progress(path: Path, commit: str, result) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"commit": commit, **asdict(result)}) + "\n")


def load_progress(path: Path, commit: str, cls, carry: Sequence[str] = ()) -> tuple[dict, list]:
    """Finished results by question id, and the commits they came from.

    Results of another commit are used only if it is named in `carry` (a prefix of at least 7
    characters), which a person does after writing the reason into the decision note.
    """
    if not path.exists():
        return {}, []
    results, commits = {}, set()
    for line in path.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        saved_at = record.pop("commit")
        if saved_at != commit and not any(len(c) >= 7 and saved_at.startswith(c) for c in carry):
            raise SystemExit(
                f"{path} holds results from commit {saved_at[:10]}. Decision 0011: write down "
                f"why in the note, then pass --carry-from {saved_at[:7]}."
            )
        result = getattr(cls, "from_record", lambda r: cls(**r))(record)
        if result.finished:
            results[result.question_id] = result
            commits.add(saved_at)
    return results, sorted(commits)


def check_test_run(
    split: str, *, no_record: bool, dirty: bool, recorded_id: int | None
) -> str | None:
    """Why a test-split run may not start, or None. The dev split is never refused."""
    if split != "test":
        return None
    if recorded_id is not None:
        return f"the test split was already run: eval_runs id={recorded_id}"
    if no_record:
        return "the test split is always recorded: --no-record would be a look without a row"
    if dirty:
        return "uncommitted changes: commit first, so the row names the code that was measured"
    return None
