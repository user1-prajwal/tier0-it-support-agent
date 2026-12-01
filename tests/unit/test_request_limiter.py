from app.auth.ratelimit import RequestLimiter


def test_allows_a_burst_then_says_how_long_to_wait_and_recovers_with_the_window():
    now = [0.0]
    limiter = RequestLimiter(max_requests=2, window_seconds=60, clock=lambda: now[0])

    assert limiter.check("user:1") == 0.0  # t=0 allowed
    now[0] = 10.0
    assert limiter.check("user:1") == 0.0  # t=10 allowed
    now[0] = 20.0
    assert limiter.check("user:1") == 40.0  # blocked: the t=0 request leaves the window at t=60
    assert limiter.check("user:2") == 0.0  # another user is unaffected

    now[0] = 61.0
    assert limiter.check("user:1") == 0.0  # t=0 expired; the blocked try was not counted
    now[0] = 62.0
    assert limiter.check("user:1") == 8.0  # window now holds t=10 and t=61: next free at t=70