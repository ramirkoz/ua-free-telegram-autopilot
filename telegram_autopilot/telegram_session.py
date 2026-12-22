"""One connection at a time for the operator's Telegram user session.

Telegram cancels a session that sends requests over two parallel connections
(AUTH_KEY_DUPLICATED, https://core.telegram.org/api/errors), and the operator has
to log in again. Whatever connects with the stored session holds this lock until
it has disconnected.
"""
from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Iterator

SESSION_LOCK = threading.Lock()


@contextmanager
def exclusive_session(wait_seconds: float) -> Iterator[None]:
    """Also usable as a decorator."""
    if not SESSION_LOCK.acquire(timeout=wait_seconds):
        raise RuntimeError("Сесія Telegram зайнята іншою операцією. Спробуйте за кілька хвилин.")
    try:
        yield
    finally:
        SESSION_LOCK.release()
