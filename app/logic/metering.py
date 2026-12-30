"""Decides how to treat a billable request. No database, no HTTP."""

from typing import Literal

Decision = Literal["new", "retry", "conflict"]


def classify_request(saved_hash: str | None, new_hash: str) -> Decision:
    """Compare a request with the one saved earlier under the same key.

    saved_hash is None when this tenant has not used the key before.
    """
    if saved_hash is None:
        return "new"
    if saved_hash == new_hash:
        return "retry"
    return "conflict"