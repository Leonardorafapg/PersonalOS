"""Tiny in-memory brute-force guard for password endpoints (single-instance deployment)."""

import time
from collections import defaultdict, deque

WINDOW = 300  # seconds
MAX_FAILS = 10
# Per account, whatever the IP: X-Forwarded-For can be forged.
MAX_ACCOUNT_FAILS = 30
_fails: dict[str, deque] = defaultdict(deque)


def blocked(key: str, limit: int = MAX_FAILS) -> bool:
    q = _fails[key]
    now = time.time()
    while q and now - q[0] > WINDOW:
        q.popleft()
    return len(q) >= limit


def record_failure(key: str) -> None:
    _fails[key].append(time.time())


def reset(key: str) -> None:
    _fails.pop(key, None)
