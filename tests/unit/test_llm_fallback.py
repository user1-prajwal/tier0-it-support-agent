import pytest

from app.llm.client import BadRequest, LLMResult, ProviderDown, RateLimited
from app.llm.fallback import AllProvidersFailed, FallbackLLM

MSG = [{"role": "user", "content": "hi"}]


# If your error constructors differ, these three helpers are the only lines to adapt.
def rate_limited(retry_after):
    return RateLimited("rate limited", retry_after=retry_after)


def down():
    return ProviderDown("down")


def bad():
    return BadRequest("bad request")


def ok(name):
    return LLMResult(
        text="ok", tokens_in=1, tokens_out=1, latency_ms=0, provider=name, model="m", cached=False
    )


class FakeClock:
    """Time only moves when something sleeps or a provider 'takes time'. No real waiting."""

    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class Scripted:
    """A provider that replays outcomes in order and burns simulated time, like a real call
    that is cut off by its timeout."""

    trust_class = "external"
    model = "m"

    def __init__(self, name, outcomes, clock, cost=0.0):
        self.provider = name
        self._outcomes = list(outcomes)
        self._clock = clock
        self._cost = cost
        self.calls = []

    def chat(self, messages, *, json_mode=False, max_tokens=600, temperature=0.0, timeout=None):
        self.calls.append({"timeout": timeout})
        self._clock.now += min(self._cost, timeout) if timeout is not None else self._cost
        if not self._outcomes:
            raise AssertionError(f"{self.provider} called more often than scripted")
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def make(chain, clock, **kw):
    return FallbackLLM(
        chain, clock=clock.monotonic, sleep=clock.sleep, jitter=lambda cap: cap, **kw
    )


def test_healthy_first_provider_answers_without_waiting_and_timeout_is_clipped():
    clock = FakeClock()
    a, b = Scripted("a", [ok("a")], clock), Scripted("b", [], clock)
    result = make([a, b], clock, deadline_s=4.0, call_timeout_s=10.0).chat(MSG)
    assert result.provider == "a" and b.calls == [] and clock.sleeps == []
    assert a.calls[0]["timeout"] == 4.0  # min(per-call cap, time left in the budget)


def test_provider_down_gets_bounded_exponential_backoff_then_the_next_provider():
    clock = FakeClock()
    a = Scripted("a", [down(), down(), down()], clock)
    b = Scripted("b", [ok("b")], clock)
    result = make([a, b], clock, backoff_base_s=0.5, retries_per_provider=2).chat(MSG)
    assert result.provider == "b" and len(a.calls) == 3 and len(b.calls) == 1
    assert clock.sleeps == [0.5, 1.0]  # doubles each time, and stops after the bound


def test_retry_after_is_honoured_only_when_it_fits_the_budget():
    clock = FakeClock()
    a = Scripted("a", [rate_limited(3.0), ok("a")], clock)
    assert make([a], clock, deadline_s=20.0).chat(MSG).provider == "a"
    assert clock.sleeps == [3.0] and len(a.calls) == 2

    clock = FakeClock()
    a, b = Scripted("a", [rate_limited(8.0)], clock), Scripted("b", [ok("b")], clock)
    assert make([a, b], clock, deadline_s=20.0, max_retry_wait_s=5.0).chat(MSG).provider == "b"
    assert clock.sleeps == [] and len(a.calls) == 1  # fits the budget, but over our own cap

    clock = FakeClock()  # short enough for the cap, but longer than the time left
    a, b = Scripted("a", [rate_limited(4.0)], clock), Scripted("b", [ok("b")], clock)
    assert make([a, b], clock, deadline_s=3.0).chat(MSG).provider == "b"
    assert clock.sleeps == [] and len(a.calls) == 1

    clock = FakeClock()  # a provider that keeps rate-limiting is not retried forever
    a = Scripted("a", [rate_limited(1.0), rate_limited(1.0)], clock)
    b = Scripted("b", [ok("b")], clock)
    assert make([a, b], clock, retries_per_provider=1).chat(MSG).provider == "b"
    assert clock.sleeps == [1.0] and len(a.calls) == 2


@pytest.mark.parametrize(
    ("cost", "backoff", "b_calls"),
    [
        (6.0, 0.5, 0),  # a retry fits, then the budget runs out mid-call: b never starts
        (9.0, 2.0, 1),  # the backoff would overshoot, so it is skipped and b gets the rest
    ],
)
def test_total_deadline_is_never_exceeded(cost, backoff, b_calls):
    clock = FakeClock()
    a = Scripted("a", [down(), down()], clock, cost=cost)
    b = Scripted("b", [down(), down()], clock, cost=cost)
    with pytest.raises(AllProvidersFailed) as err:
        make([a, b], clock, deadline_s=10.0, call_timeout_s=10.0, backoff_base_s=backoff).chat(MSG)
    assert clock.now <= 10.0 and len(b.calls) == b_calls
    assert err.value.attempts  # the reasons are kept, for logs and the abstain path


def test_bad_request_is_not_retried_but_the_next_provider_still_gets_a_chance():
    clock = FakeClock()
    a, b = Scripted("a", [bad()], clock), Scripted("b", [ok("b")], clock)
    assert make([a, b], clock).chat(MSG).provider == "b"
    assert len(a.calls) == 1 and clock.sleeps == []


def test_a_rate_limit_without_retry_after_moves_on_at_once_without_waiting():
    clock = FakeClock()
    a, b = Scripted("a", [rate_limited(None)], clock), Scripted("b", [ok("b")], clock)
    assert make([a, b], clock).chat(MSG).provider == "b"
    assert clock.sleeps == [] and len(a.calls) == 1  # no retry on a, and no waiting

    clock = FakeClock()  # as the only provider, the call fails at once instead of waiting
    a = Scripted("a", [rate_limited(None)], clock)
    with pytest.raises(AllProvidersFailed):
        make([a], clock).chat(MSG)
    assert clock.sleeps == [] and len(a.calls) == 1