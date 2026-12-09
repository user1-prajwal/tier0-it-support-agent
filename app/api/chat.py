"""POST /chat: ask a question, or ask for an action.

This layer does HTTP things only: authenticate, validate, rate-limit, make the run
idempotent, call the orchestrator, shape the reply. It contains no retrieval or prompt logic.
"""

import logging
import math
import re
import threading
from functools import lru_cache
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import Engine

from app.api.http import UNPROCESSABLE, stored_reply
from app.auth.deps import current_user, get_settings
from app.auth.ratelimit import RequestLimiter
from app.config import Settings
from app.db.runs import IdempotencyConflict, create_or_get_run, get_run, hash_request
from app.db.session import get_engine
from app.db.users import User
from app.llm.factory import LLMConfigError, build_llm
from app.observability.context import bind
from app.orchestrator.handle import handle_question
from app.orchestrator.runner import INTERNAL_ERROR_MESSAGE, Pipeline
from app.orchestrator.wiring import build_pipeline, load_embedder, load_reranker

logger = logging.getLogger(__name__)
router = APIRouter()

IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")
# BRIEF section 11, "resource exhaustion": one question cannot be a whole document. The chat page
# uses the same number for its text box.
QUESTION_MAX = 2000


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a misspelt field is an error, not ignored
    question: str

    @field_validator("question")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("The question must not be empty.")
        if len(value) > QUESTION_MAX:
            raise ValueError(f"The question must be at most {QUESTION_MAX} characters.")
        return value


class ChatResponse(BaseModel):
    run_id: int
    # RUNNING, AWAITING_APPROVAL (an action is waiting for a person), SUCCEEDED, ABSTAINED, FAILED
    status: str
    reply: dict[str, Any] | None  # null while the run is still RUNNING


@lru_cache
def get_request_limiter() -> RequestLimiter:
    settings = get_settings()
    return RequestLimiter(settings.chat_max_requests_per_minute, 60)


_pipeline_lock = threading.Lock()
NOT_CONFIGURED = "The answer service is not configured."
# A different cause needs a different message: the person can wait for this one, not fix it.
MODELS_UNAVAILABLE = "The answer service could not load its search models. Try again in a minute."


def get_pipeline(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    engine: Annotated[Engine, Depends(get_engine)],
) -> Pipeline:
    """Build the Pipeline on first use, then reuse it. Tests override this dependency.

    The provider settings are checked BEFORE any model is loaded, so a missing key answers 503
    at once instead of after seconds of loading. A failure is never remembered: the next request
    tries again, so fixing .env and restarting is not the only way out of a transient error.
    """
    state = request.app.state
    pipe = getattr(state, "pipeline", None)
    if pipe is not None:
        return pipe
    with _pipeline_lock:  # two first requests must not load the models twice
        pipe = getattr(state, "pipeline", None)
        if pipe is not None:
            return pipe
        try:
            stack = build_llm(settings)
        except LLMConfigError as exc:  # the message never holds a secret
            logger.error("answer service not configured: %s", exc)
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, NOT_CONFIGURED) from None
        try:
            embedder, reranker = load_embedder(settings), load_reranker(settings)
        except Exception as exc:  # a missing model file, a corrupt cache, no disk space
            logger.error("could not load the retrieval models: %s", type(exc).__name__)
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, MODELS_UNAVAILABLE) from None
        pipe = build_pipeline(settings, engine, embedder, reranker, stack)
        state.pipeline = pipe
        return pipe


@router.post("/chat")
def chat(
    body: ChatRequest,
    # current_user is listed first so a missing token is a 401, even when the service is down.
    user: Annotated[User, Depends(current_user)],
    settings: Annotated[Settings, Depends(get_settings)],
    engine: Annotated[Engine, Depends(get_engine)],
    limiter: Annotated[RequestLimiter, Depends(get_request_limiter)],
    pipe: Annotated[Pipeline, Depends(get_pipeline)],
    idempotency_key: Annotated[str | None, Header()] = None,
) -> ChatResponse:
    if idempotency_key is None or not IDEMPOTENCY_KEY.match(idempotency_key):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Send an Idempotency-Key header of 8 to 128 letters, digits, or . _ : -",
        )
    if len(body.question) > settings.max_question_chars:
        raise HTTPException(
            UNPROCESSABLE,
            f"The question is longer than {settings.max_question_chars} characters.",
        )

    wait = limiter.check(f"user:{user.id}")
    if wait > 0:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many questions. Try again shortly.",
            headers={"Retry-After": str(max(1, math.ceil(wait)))},
        )

    try:
        run, created = create_or_get_run(
            engine,
            user_id=user.id,
            idempotency_key=idempotency_key,
            question=body.question,
            request_hash=hash_request({"question": body.question}),
        )
    except IdempotencyConflict:
        raise HTTPException(
            UNPROCESSABLE,
            "This Idempotency-Key was already used with a different request.",
        ) from None

    bind(run_id=run.id)
    if created:
        try:
            handle_question(pipe, user, run)
        except Exception as exc:
            # The orchestrator already marked the run FAILED. Log the type and run id only:
            # the message could contain the user's question.
            logger.error("run %s failed: %s", run.id, type(exc).__name__)
            raise HTTPException(
                status.HTTP_500_INTERNAL_SERVER_ERROR, INTERNAL_ERROR_MESSAGE
            ) from None

    # Always answer from the stored row, so a first request and its replay look identical.
    stored = get_run(engine, run.id, user_id=user.id)
    if stored is None:  # cannot happen: we just created or found it for this user
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, INTERNAL_ERROR_MESSAGE)
    return ChatResponse(
        run_id=stored.id, status=stored.status, reply=stored_reply(stored.status, stored.result)
    )