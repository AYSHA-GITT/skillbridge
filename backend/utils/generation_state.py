"""
Database-backed coordination for content that is expensive to generate or fetch
(AI quiz questions, AI roadmaps, YouTube and GitHub lookups).

For each key it guarantees, across threads and server processes:
  * single flight - only one request generates the content, the others wait for it;
  * a cool-down after a failure - nobody retries until next_attempt_at.

A lease expires by itself, so a crashed worker cannot block a key forever. These functions
commit the session: call them before starting other database changes in a request.
"""
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from sqlalchemy import or_, update
from sqlalchemy.exc import IntegrityError

from extensions import db
from models import ContentGenerationState as State

LEASE_SECONDS = 90
BACKOFF_SECONDS = (300, 600, 1200, 2400, 3600)     # 5 min ... 1 h
WAIT_SECONDS = 25.0
POLL_SECONDS = 0.4


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def get(key: str) -> Optional[State]:
    return db.session.get(State, key, populate_existing=True)


def begin(key: str, lease_seconds: int = LEASE_SECONDS) -> Optional[str]:
    """Claim the key. Returns an owner token, or None while another request holds it or
    it is cooling down after a failure."""
    if get(key) is None:
        try:
            db.session.add(State(key=key, status="new", failure_count=0))
            db.session.commit()
        except IntegrityError:
            db.session.rollback()      # another request created it at the same moment
    now, owner = _now(), uuid.uuid4().hex
    claimed = db.session.execute(
        update(State)
        .where(State.key == key)
        .where(or_(State.lease_owner.is_(None), State.lease_expires_at < now))
        .where(or_(State.next_attempt_at.is_(None), State.next_attempt_at <= now))
        .values(lease_owner=owner, lease_expires_at=now + timedelta(seconds=lease_seconds),
                status="running", updated_at=now)
        .execution_options(synchronize_session=False))
    db.session.commit()
    return owner if claimed.rowcount == 1 else None


def _finish(key: str, owner: str, **values) -> bool:
    now = _now()
    done = db.session.execute(
        update(State).where(State.key == key, State.lease_owner == owner)
        .values(lease_owner=None, lease_expires_at=None, updated_at=now, **values)
        .execution_options(synchronize_session=False))
    db.session.commit()
    return done.rowcount == 1


def owns(key: str, owner: str) -> bool:
    """False once the lease was taken over, i.e. this worker was too slow to store its result."""
    state = get(key)
    return bool(state and state.lease_owner == owner)


def succeed(key: str, owner: str) -> bool:
    return _finish(key, owner, status="ready", failure_count=0, next_attempt_at=None, last_error=None,
                   last_success_at=_now())


def fail(key: str, owner: str, reason: str, retry_after: float = 0) -> bool:
    """Record a failure. The next attempt is allowed after retry_after seconds or the
    growing back-off, whichever is later (at most one hour)."""
    state = get(key)
    failures = (state.failure_count or 0) + 1 if state else 1
    backoff = BACKOFF_SECONDS[min(failures, len(BACKOFF_SECONDS)) - 1]
    wait = min(max(backoff, retry_after), BACKOFF_SECONDS[-1])
    return _finish(key, owner, status="failed", failure_count=failures, last_error=reason[:200],
                   next_attempt_at=_now() + timedelta(seconds=wait))


def in_progress(key: str) -> bool:
    state = get(key)
    return bool(state and state.lease_owner and state.lease_expires_at and state.lease_expires_at > _now())


def seconds_until_retry(key: str) -> int:
    state = get(key)
    if not state or not state.next_attempt_at:
        return 0
    return max(0, int((state.next_attempt_at - _now()).total_seconds()) + 1)


def wait_until_done(key: str, ready: Callable[[], bool] = lambda: False, timeout: float = WAIT_SECONDS) -> None:
    """Wait while another request holds the key, until it finishes, ready() is true or timeout."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        db.session.commit()            # end the read transaction so new rows become visible
        if ready() or not in_progress(key):
            return
        time.sleep(POLL_SECONDS)
