"""Sends requests at the same moment, to prove that the tenant lock works."""

import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from app.data.queries import sum_usage
from tests.helpers import add_earlier_usage, calls_used, generate


@pytest.fixture(autouse=True)
def slow_counting(monkeypatch):
    """Pause between counting and saving, where a race would happen.

    Without this, the gap is so short that a missing lock is usually not noticed.
    """

    def count_then_pause(*args):
        used = sum_usage(*args)
        time.sleep(0.05)
        return used

    monkeypatch.setattr("app.data.usage.sum_usage", count_then_pause)


def send_together(client, headers, keys):
    """Send one small request per key, all at the same moment."""
    start_line = Barrier(len(keys), timeout=10)

    def send(key):
        start_line.wait()
        return generate(client, headers, key)

    with ThreadPoolExecutor(len(keys)) as helpers:
        return list(helpers.map(send, keys))


def test_ten_requests_for_the_last_call_allow_exactly_one(client, engine, add_customer):
    acme, headers = add_customer("Acme", "Free")
    add_earlier_usage(engine, acme, calls=999, tokens=0)
    keys = [f"request-{number}" for number in range(10)]

    replies = send_together(client, headers, keys)

    codes = [reply.status_code for reply in replies]
    assert codes.count(200) == 1
    assert codes.count(429) == 9
    assert calls_used(client, headers) == 1_000


def test_same_request_sent_twice_together_is_charged_once(client, add_customer):
    _, headers = add_customer("Acme", "Free")

    first, second = send_together(client, headers, ["abc", "abc"])

    assert (first.status_code, second.status_code) == (200, 200)
    assert first.json() == second.json()
    assert calls_used(client, headers) == 1
