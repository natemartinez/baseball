"""Flask-app-scoped session state and concurrency-safe session manager."""

from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass, field
import re
import threading
import time
from typing import Any, Iterator, Optional

from backend.api.play_cache import PlayCache


DEFAULT_SESSION_ID = 'default'
SESSION_ID_PATTERN = re.compile(r'^[A-Za-z0-9_-]{1,64}$')


def validate_session_id(raw_id: Optional[str]) -> str:
    """Validate an incoming X-Session-Id header, defaulting to 'default' when absent."""
    if raw_id is None or raw_id == '':
        return DEFAULT_SESSION_ID
    if not isinstance(raw_id, str) or not SESSION_ID_PATTERN.fullmatch(raw_id):
        raise ValueError(
            'Invalid X-Session-Id header; expected 1-64 characters matching [A-Za-z0-9_-].'
        )
    return raw_id


@dataclass
class SessionState:
    """Isolated per-visitor simulation state and reentrant lock."""

    session_id: str
    engine: Optional[Any] = None
    home_roster: Optional[dict] = None
    away_roster: Optional[dict] = None
    lock: threading.RLock = field(default_factory=threading.RLock)
    last_access: float = field(default_factory=time.monotonic)
    active_requests: int = 0
    play_cache: PlayCache = field(default_factory=PlayCache)


class SessionManager:
    """Thread-safe, bounded LRU/TTL store for SessionState instances."""

    def __init__(self, max_sessions: int = 500, ttl_seconds: float = 7200.0) -> None:
        self.max_sessions = max_sessions
        self.ttl_seconds = ttl_seconds
        self._lock = threading.Lock()
        self._sessions: OrderedDict[str, SessionState] = OrderedDict()

    def _evict_expired_locked(self, now: float) -> None:
        expired = [
            sid
            for sid, sess in self._sessions.items()
            if sess.active_requests == 0 and (now - sess.last_access) > self.ttl_seconds
        ]
        for sid in expired:
            self._sessions.pop(sid, None)

    def _evict_lru_idle_locked(self) -> None:
        while len(self._sessions) >= self.max_sessions:
            victim_id = next(
                (sid for sid, sess in self._sessions.items() if sess.active_requests == 0),
                None,
            )
            if victim_id is None:
                break
            self._sessions.pop(victim_id, None)

    def peek(self, session_id: str) -> Optional[SessionState]:
        """Inspect a session without creating it or mutating LRU order."""
        with self._lock:
            now = time.monotonic()
            self._evict_expired_locked(now)
            return self._sessions.get(session_id)

    @contextmanager
    def checkout(self, session_id: str) -> Iterator[SessionState]:
        """Acquire a session, mark it in-flight, and hold its per-session lock."""
        with self._lock:
            now = time.monotonic()
            self._evict_expired_locked(now)
            session = self._sessions.get(session_id)
            if session is not None:
                self._sessions.move_to_end(session_id)
            else:
                self._evict_lru_idle_locked()
                session = SessionState(session_id=session_id, last_access=now)
                self._sessions[session_id] = session
            session.last_access = now
            session.active_requests += 1

        try:
            with session.lock:
                yield session
        finally:
            with self._lock:
                session.active_requests = max(0, session.active_requests - 1)
                session.last_access = time.monotonic()
