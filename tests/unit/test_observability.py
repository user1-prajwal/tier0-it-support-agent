"""Request IDs and JSON logging (BRIEF section 13). Pure Python: no database, no web framework.

The middleware is a plain ASGI callable, so these tests call it by hand with a tiny fake app.
"""

import asyncio
import contextvars
import io
import json
import logging
import threading

import pytest

from app.observability import context
from app.observability.logging import JsonFormatter, configure_logging
from app.observability.middleware import RequestContextMiddleware


@pytest.fixture(autouse=True)
def clean_logging():
    """configure_logging changes the root logger. Put it back after every test."""
    root = logging.getLogger()
    before, level = list(root.handlers), root.level
    access = logging.getLogger("uvicorn.access")
    was_disabled = access.disabled
    yield
    root.handlers[:] = before
    root.setLevel(level)
    access.disabled = was_disabled


def make_record(message="hello", level=logging.INFO, exc_info=None, **extra):
    return logging.getLogger("tests").makeRecord(
        "tests", level, "file.py", 1, message, (), exc_info, extra=extra
    )


def as_json(record):
    line = JsonFormatter().format(record)
    assert "\n" not in line  # one event, one line
    return json.loads(line)


# --- the context ------------------------------------------------------------------------------


def test_outside_a_request_there_is_no_context_and_binding_does_nothing():
    context.bind(user_id=1)

    assert context.snapshot() == {} and context.current_request_id() is None


def test_a_field_bound_in_another_thread_is_seen_by_the_rest_of_the_request():
    # FastAPI runs each sync dependency and endpoint in its own worker thread on a COPY of the
    # context. The copy shares the same dict, so a field bound by the login dependency is still
    # there when the endpoint logs.
    token = context.start("req-12345678")
    try:
        copied = contextvars.copy_context()
        worker = threading.Thread(target=lambda: copied.run(context.bind, user_id=7))
        worker.start()
        worker.join()

        assert context.snapshot() == {"request_id": "req-12345678", "user_id": 7}
    finally:
        context.end(token)

    assert context.snapshot() == {}


def test_only_the_known_fields_can_be_bound():
    token = context.start("req-12345678")
    try:
        with pytest.raises(ValueError):
            context.bind(question="what is the vpn password")
    finally:
        context.end(token)


# --- the JSON line ----------------------------------------------------------------------------


def test_a_log_line_is_json_with_the_standard_fields():
    entry = as_json(make_record("step done", step="retrieve", latency_ms=12.5, tokens_in=3))

    assert entry["level"] == "INFO" and entry["logger"] == "tests"
    assert entry["message"] == "step done"
    assert entry["step"] == "retrieve" and entry["latency_ms"] == 12.5 and entry["tokens_in"] == 3
    assert entry["ts"].endswith("+00:00")  # UTC


def test_fields_that_are_not_set_are_left_out():
    entry = as_json(make_record("plain"))

    assert set(entry) == {"ts", "level", "logger", "message"}


def test_the_request_context_is_added_to_every_line():
    token = context.start("req-12345678")
    try:
        context.bind(user_id=4, run_id=9)
        entry = as_json(make_record("inside a request"))
    finally:
        context.end(token)

    assert (entry["request_id"], entry["user_id"], entry["run_id"]) == ("req-12345678", 4, 9)


def test_only_listed_fields_are_written_so_a_question_cannot_slip_in_through_extra():
    entry = as_json(make_record("oops", question="my password is hunter2", prompt="secret text"))

    assert "hunter2" not in json.dumps(entry) and "secret text" not in json.dumps(entry)


def test_a_newline_in_a_message_cannot_forge_a_second_log_line():
    entry = as_json(make_record('first\n{"level": "CRITICAL", "message": "forged"}'))

    assert entry["level"] == "INFO"  # still one JSON object, one line


def test_an_exception_is_logged_by_type_only():
    try:
        raise RuntimeError("the user's question was: reset my vpn")
    except RuntimeError:
        import sys

        entry = as_json(make_record("boom", logging.ERROR, exc_info=sys.exc_info()))

    assert entry["exc_type"] == "RuntimeError"
    assert "reset my vpn" not in json.dumps(entry)


def test_configure_logging_writes_json_replaces_only_its_own_handler_and_is_repeatable():
    foreign = logging.NullHandler()
    logging.getLogger().addHandler(foreign)
    first, second = io.StringIO(), io.StringIO()

    configure_logging("INFO", stream=first)
    configure_logging("INFO", stream=second)  # a second call replaces the first, not adds
    logging.getLogger("app.somewhere").info("hello")

    assert first.getvalue() == ""
    assert json.loads(second.getvalue())["message"] == "hello"
    assert foreign in logging.getLogger().handlers  # someone else's handler is left alone


# --- the middleware ---------------------------------------------------------------------------


def fake_app(status=200, seen=None, boom=False):
    async def app(scope, receive, send):
        if seen is not None:
            seen.append(context.current_request_id())
        if boom:
            raise RuntimeError("crash")
        await send(
            {"type": "http.response.start", "status": status, "headers": [(b"x-other", b"1")]}
        )
        await send({"type": "http.response.body", "body": b"ok"})

    return app


def call(app, *, path="/thing", headers=(), kind="http", errors=None):
    """Run one request through the middleware. Returns (sent messages, id seen after it ended).

    An exception from the app is raised, unless `errors` (a list) is given: then it is put there.
    """
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {"type": kind, "method": "GET", "path": path, "headers": list(headers)}

    async def scenario():
        failure = None
        try:
            await RequestContextMiddleware(app)(scope, receive, send)
        except Exception as exc:
            failure = exc
        return context.current_request_id(), failure  # read after the request, even after a crash

    after, failure = asyncio.run(scenario())
    if failure is not None:
        if errors is None:
            raise failure
        errors.append(failure)
    return sent, after


def header(sent, name=b"x-request-id"):
    start = next(m for m in sent if m["type"] == "http.response.start")
    return [v for k, v in start["headers"] if k == name]


def test_a_request_without_an_id_gets_a_fresh_one_in_the_response_header():
    seen = []

    sent, after = call(fake_app(seen=seen))

    (value,) = header(sent)
    assert len(value) == 32 and value.decode() == seen[0]  # the app saw the same id
    assert header(sent, b"x-other") == [b"1"]  # the app's own headers are kept
    assert after is None  # the context is gone once the request has ended


def test_two_requests_get_two_different_ids():
    first, _ = call(fake_app())
    second, _ = call(fake_app())

    assert header(first) != header(second)


def test_a_sensible_id_from_the_client_is_kept_so_a_trace_can_span_systems():
    sent, _ = call(fake_app(), headers=[(b"x-request-id", b"trace-ABC_123.x")])

    assert header(sent) == [b"trace-ABC_123.x"]


@pytest.mark.parametrize(
    "bad",
    [b"short", b"x" * 65, b"has space in it", b'inj"ected\r\nx', b"", "café-12345678".encode()],
)
def test_an_odd_id_from_the_client_is_replaced_not_trusted(bad):
    sent, _ = call(fake_app(), headers=[(b"x-request-id", bad)])

    (value,) = header(sent)
    assert value != bad and len(value) == 32


def test_the_request_line_is_logged_once_with_the_id_the_method_the_status_and_the_time():
    stream = io.StringIO()
    configure_logging("INFO", stream=stream)

    sent, _ = call(fake_app(status=404), path="/approvals/12/decision")

    (line,) = stream.getvalue().splitlines()
    entry = json.loads(line)
    assert entry["message"] == "request"
    assert entry["request_id"] == header(sent)[0].decode()
    assert (entry["method"], entry["path"]) == ("GET", "/approvals/12/decision")
    assert entry["status"] == 404
    assert entry["latency_ms"] >= 0


def test_the_health_check_is_logged_only_at_debug_level():
    stream = io.StringIO()
    configure_logging("INFO", stream=stream)

    call(fake_app(), path="/health")

    assert stream.getvalue() == ""


def test_a_crash_is_logged_as_500_with_the_id_and_still_raised_and_the_context_is_cleared():
    stream = io.StringIO()
    configure_logging("INFO", stream=stream)
    seen, errors = [], []

    _, after = call(fake_app(seen=seen, boom=True), errors=errors)

    assert [type(e) for e in errors] == [RuntimeError]  # the crash is not swallowed
    entry = json.loads(stream.getvalue().splitlines()[0])
    assert entry["status"] == 500 and entry["request_id"] == seen[0]
    assert after is None


def test_anything_that_is_not_http_passes_straight_through():
    reached = []

    async def app(scope, receive, send):
        reached.append((scope["type"], context.current_request_id()))

    call(app, kind="lifespan")

    assert reached == [("lifespan", None)]  # no id is made for the start-up message