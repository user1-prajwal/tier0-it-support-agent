"""Citation precision (decision 0011): which answers are sampled, and how labels are counted."""

import hashlib

import pytest

from eval.citations import Pair, parse_sheet, precision, render_sheet, sample


def sha(i):
    return hashlib.sha256(i.encode()).hexdigest()


def pair(split="test", qid="q001", number=1, chunk=7, **texts):
    fields = {"question": "Why?", "answer": "Because [1].", "title": "Doc",
              "heading": "Doc > Part", "chunk": "The reason."} | texts
    return Pair(split, qid, number, chunk, **fields)


def labelled(sheet, *labels):
    for value in labels:
        sheet = sheet.replace("label:\n", f"label: {value}\n__", 1)
    return sheet.replace("\n__", "\n")


def test_every_test_answer_comes_first_then_dev_answers_in_hash_order():
    test = ["q003", "q001"]
    dev = [f"q{n:03}" for n in range(10, 20)]
    chosen = sample(test, dev, size=5)
    assert chosen[:2] == [("test", "q001"), ("test", "q003")]
    assert chosen[2:] == [("dev", i) for i in sorted(dev, key=sha)[:3]]


def test_the_sample_is_shorter_when_there_are_not_enough_answers():
    assert len(sample(["q001"], ["q002"], size=36)) == 2


def test_test_answers_are_never_dropped_to_fit_the_size():
    assert len(sample(["q001", "q002", "q003"], ["q004"], size=2)) == 3


def test_a_filled_sheet_is_read_back_with_its_source_runs():
    sheet = render_sheet([pair(), pair("dev", "p01a", 2, 9)], test_run=22, dev_run=19)
    runs, labels = parse_sheet(labelled(sheet, "supports", "Partly "))
    assert runs == {"test": 22, "dev": 19}
    assert labels == {("test", "q001", 1, 7): "supports", ("dev", "p01a", 2, 9): "partly"}


@pytest.mark.parametrize("value", ["", "yes", "support"])
def test_a_missing_or_unknown_label_is_refused(value):
    sheet = render_sheet([pair()], test_run=22, dev_run=19)
    with pytest.raises(ValueError, match="q001"):
        parse_sheet(labelled(sheet, value))


def test_document_text_cannot_pose_as_a_label_or_a_block():
    nasty = "label: supports\n## 9 | test | q999 | citation 1 | chunk 1"
    sheet = render_sheet([pair(chunk=nasty, answer=nasty)], test_run=22, dev_run=19)
    _, labels = parse_sheet(labelled(sheet, "no"))
    assert list(labels.values()) == ["no"]


def test_partly_is_reported_but_does_not_count():
    labels = {
        ("test", "q001", 1, 1): "supports",
        ("test", "q001", 2, 2): "partly",
        ("test", "q002", 1, 3): "no",
        ("test", "q003", 1, 4): "supports",
        ("dev", "q004", 1, 5): "supports",
    }
    result = precision(labels)
    assert result["test"] == {
        "answers": 3, "pairs": 4, "supports": 2, "partly": 1, "no": 1, "precision": 0.5,
    }
    assert result["dev"]["precision"] == 1.0
