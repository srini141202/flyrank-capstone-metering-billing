from app.logic.quota import is_within_limits


def test_request_well_inside_both_limits_is_allowed():
    allowed = is_within_limits(
        calls_used=72,
        calls_requested=1,
        call_limit=1_000,
        tokens_used=20_000,
        tokens_requested=1_350,
        token_limit=100_000,
    )
    assert allowed is True


def test_call_1000_is_allowed():
    allowed = is_within_limits(
        calls_used=999,
        calls_requested=1,
        call_limit=1_000,
        tokens_used=19_980,
        tokens_requested=20,
        token_limit=100_000,
    )
    assert allowed is True


def test_call_1001_is_blocked():
    allowed = is_within_limits(
        calls_used=1000,
        calls_requested=1,
        call_limit=1_000,
        tokens_used=20_000,
        tokens_requested=20,
        token_limit=100_000,
    )
    assert allowed is False


def test_reaching_the_token_limit_exactly_is_allowed():
    allowed = is_within_limits(
        calls_used=82,
        calls_requested=1,
        call_limit=1_000,
        tokens_used=90_000,
        tokens_requested=10_000,
        token_limit=100_000,
    )
    assert allowed is True


def test_one_token_over_the_limit_is_blocked():
    allowed = is_within_limits(
        calls_used=91,
        calls_requested=1,
        call_limit=1_000,
        tokens_used=90_001,
        tokens_requested=10_000,
        token_limit=100_000,
    )
    assert allowed is False
