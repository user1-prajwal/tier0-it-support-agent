"""The question a person may send to POST /chat (BRIEF section 11, "resource exhaustion")."""

import pytest
from pydantic import ValidationError

from app.api.chat import QUESTION_MAX, ChatRequest


def test_a_question_of_exactly_the_limit_is_accepted():
    assert len(ChatRequest(question="x" * QUESTION_MAX).question) == QUESTION_MAX


def test_a_question_one_character_over_the_limit_is_refused():
    with pytest.raises(ValidationError):
        ChatRequest(question="x" * (QUESTION_MAX + 1))


def test_spaces_around_the_question_do_not_count_towards_the_limit():
    assert ChatRequest(question="  " + "x" * QUESTION_MAX + "  \n").question == "x" * QUESTION_MAX