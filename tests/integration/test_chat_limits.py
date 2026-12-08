"""An over-long question is refused with 422 before a run is created or a model is called."""

from sqlalchemy import text

from app.api.chat import QUESTION_MAX, get_pipeline, get_request_limiter
from app.auth.ratelimit import RequestLimiter
from app.llm.fake import FakeLLM

PASSWORD = "password-for-tests"


class RecordingPipeline:
    """Stands in for the real pipeline. FastAPI builds it while it checks the request, before it
    knows the question is too long, so the test cannot demand that it is never built. What matters
    is that nothing is asked of it: no run is stored and the model is never called."""

    def __init__(self):
        self.llm = FakeLLM([])


def test_a_question_over_the_limit_is_a_422_with_no_run_and_no_model_call(auth_client, engine):
    pipe = RecordingPipeline()
    overrides = auth_client.app.dependency_overrides
    overrides[get_pipeline] = lambda: pipe
    overrides[get_request_limiter] = lambda: RequestLimiter(100, 60)
    login = auth_client.post(
        "/auth/login", json={"email": "alice@demo.local", "password": PASSWORD}
    )
    headers = {
        "Authorization": f"Bearer {login.json()['access_token']}",
        "Idempotency-Key": "too-long-key-0001",
    }

    response = auth_client.post(
        "/chat", json={"question": "x" * (QUESTION_MAX + 1)}, headers=headers
    )

    assert response.status_code == 422
    assert pipe.llm.calls == []  # the model was never asked
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM runs")).scalar() == 0