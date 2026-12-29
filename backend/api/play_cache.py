"""Bounded idempotency cache and state merge-patch helpers for the play API."""

from collections import OrderedDict
import copy
import time
from typing import Any, Callable, Dict, Optional

DEFAULT_PLAY_CACHE_MAX_ENTRIES = 128
DEFAULT_PLAY_CACHE_TTL_SECONDS = 120.0
_DELETE_SENTINEL = "$delete"


class PlayCache:
    """Small per-session LRU/TTL cache for idempotent play responses."""

    def __init__(
        self,
        max_entries: int = DEFAULT_PLAY_CACHE_MAX_ENTRIES,
        ttl_seconds: float = DEFAULT_PLAY_CACHE_TTL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_entries = max(1, int(max_entries))
        self.ttl_seconds = max(0.0, float(ttl_seconds))
        self._clock = clock
        self._entries: "OrderedDict[str, tuple[float, Dict[str, Any]]]" = OrderedDict()

    def _purge_expired_locked(self, now: float) -> None:
        if self.ttl_seconds <= 0:
            return
        expired = [key for key, (expires_at, _) in self._entries.items() if expires_at <= now]
        for key in expired:
            self._entries.pop(key, None)

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        now = self._clock()
        self._purge_expired_locked(now)
        entry = self._entries.get(key)
        if entry is None:
            return None
        self._entries.move_to_end(key)
        return copy.deepcopy(entry[1])

    def put(self, key: str, value: Dict[str, Any]) -> None:
        now = self._clock()
        self._purge_expired_locked(now)
        expires_at = now + self.ttl_seconds if self.ttl_seconds > 0 else float('inf')
        self._entries[key] = (expires_at, copy.deepcopy(value))
        self._entries.move_to_end(key)
        while len(self._entries) > self.max_entries:
            self._entries.popitem(last=False)

    def clear(self) -> None:
        self._entries.clear()

    def __len__(self) -> int:
        self._purge_expired_locked(self._clock())
        return len(self._entries)


def _is_delete_marker(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and len(value) == 1
        and value.get(_DELETE_SENTINEL) is True
    )


def make_state_patch(old: Any, new: Any) -> Any:
    """
    Builds a compact recursive state patch (lists replaced atomically).

    Changed scalar/null values are included verbatim; removed dict keys use a
    `{"$delete": true}` marker so explicit null values remain valid state.
    """
    if isinstance(old, dict) and isinstance(new, dict):
        patch: Dict[str, Any] = {}
        for key in old:
            if key not in new:
                patch[key] = {_DELETE_SENTINEL: True}
        for key, new_value in new.items():
            if key not in old:
                patch[key] = copy.deepcopy(new_value)
            elif old[key] != new_value:
                if isinstance(old[key], dict) and isinstance(new_value, dict):
                    sub_patch = make_state_patch(old[key], new_value)
                    if sub_patch:
                        patch[key] = sub_patch
                else:
                    patch[key] = copy.deepcopy(new_value)
        return patch
    return copy.deepcopy(new)


def apply_state_patch(base: Any, patch: Any) -> Any:
    """Applies the patch produced by make_state_patch without mutating inputs."""
    if _is_delete_marker(patch):
        return None
    if isinstance(patch, dict):
        result = copy.deepcopy(base) if isinstance(base, dict) else {}
        for key, value in patch.items():
            if _is_delete_marker(value):
                result.pop(key, None)
            elif isinstance(value, dict) and isinstance(result.get(key), dict):
                result[key] = apply_state_patch(result[key], value)
            else:
                result[key] = copy.deepcopy(value)
        return result
    return copy.deepcopy(patch)
