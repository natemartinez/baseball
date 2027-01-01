#!/usr/bin/env python3
"""
Fetch raw Baseball Savant Statcast data with an offline-friendly chunk cache.

Raw chunks are written to data/raw/statcast/season=YYYY/month=MM/*.parquet (or
.csv when pyarrow is unavailable) and tracked in data/raw/statcast/manifest.json
with row counts, checksums, queries, and schema version.

Network access is lazy (pybaseball / direct Savant CSV fallback). Unit tests
inject a ``fetch_fn`` and never touch the network; a live smoke test is gated
by RUN_LIVE_DATA_TESTS=1.
"""

import argparse
import datetime
import hashlib
import io
import json
from pathlib import Path
import sys
import time
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
SCRIPT_DIR = Path(__file__).resolve().parent
for path in (str(ROOT_DIR), str(SCRIPT_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

from statcast.schema import (  # noqa: E402
    SCHEMA_VERSION,
    SchemaError,
    validate_raw_frame,
)

DEFAULT_CACHE_DIR = ROOT_DIR / "data" / "raw" / "statcast"
DEFAULT_SEASONS = "2025,2026"
DEFAULT_CHUNK_DAYS = 15
DEFAULT_MAX_RETRIES = 2
DEFAULT_BACKOFF_SECONDS = 0.5
SAVANT_CSV_URL = "https://baseballsavant.mlb.com/statcast_search/csv"

TEAM_ID_TO_ABBR = {
    "147": "NYY",
    "121": "NYM",
}
TEAM_ABBR_TO_ID = {v: k for k, v in TEAM_ID_TO_ABBR.items()}


class FetchError(RuntimeError):
    """Raised when a Statcast fetch fails or returns malformed data."""


class OfflineCacheMiss(FetchError):
    """Raised in offline mode when a requested chunk is not cached/valid."""


def _parse_date(value: str) -> datetime.date:
    try:
        return datetime.date.fromisoformat(str(value))
    except ValueError as exc:
        raise FetchError(f"Invalid date (expected YYYY-MM-DD): {value}") from exc


def iter_date_chunks(
    start_date: Any, end_date: Any, chunk_days: int = DEFAULT_CHUNK_DAYS
) -> List[Tuple[datetime.date, datetime.date, int, int]]:
    """
    Splits an inclusive date range into chunks that never cross month boundaries.

    Each item is (chunk_start, chunk_end, season, month).
    """
    if isinstance(start_date, str):
        start_date = _parse_date(start_date)
    if isinstance(end_date, str):
        end_date = _parse_date(end_date)
    if end_date < start_date:
        raise ValueError("end_date must be on or after start_date")
    chunk_days = max(1, int(chunk_days))

    chunks: List[Tuple[datetime.date, datetime.date, int, int]] = []
    cursor = start_date.replace(day=1)
    while cursor <= end_date:
        if cursor.month == 12:
            next_month = cursor.replace(year=cursor.year + 1, month=1, day=1)
        else:
            next_month = cursor.replace(month=cursor.month + 1, day=1)
        month_end = next_month - datetime.timedelta(days=1)
        window_start = max(start_date, cursor)
        window_end = min(end_date, month_end)
        chunk_start = window_start
        while chunk_start <= window_end:
            chunk_end = min(window_end, chunk_start + datetime.timedelta(days=chunk_days - 1))
            chunks.append((chunk_start, chunk_end, chunk_start.year, chunk_start.month))
            chunk_start = chunk_end + datetime.timedelta(days=1)
        cursor = next_month
    return chunks


def _manifest_path(cache_dir: Path) -> Path:
    return Path(cache_dir) / "manifest.json"


def load_manifest(cache_dir: Any) -> Dict[str, Any]:
    path = _manifest_path(Path(cache_dir))
    if not path.exists():
        return {
            "schema_version": SCHEMA_VERSION,
            "source": "baseball_savant_statcast",
            "created_at": None,
            "updated_at": None,
            "chunks": [],
        }
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception as exc:
        raise FetchError(f"Manifest at {path} is unreadable: {exc}") from exc
    data.setdefault("schema_version", SCHEMA_VERSION)
    data.setdefault("source", "baseball_savant_statcast")
    data.setdefault("chunks", [])
    return data


def save_manifest(cache_dir: Any, manifest: Dict[str, Any]) -> Path:
    cache_path = Path(cache_dir)
    cache_path.mkdir(parents=True, exist_ok=True)
    path = _manifest_path(cache_path)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2, sort_keys=True)
        fh.write("\n")
    return path


def sha256_file(path: Any) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _chunk_key(start: datetime.date, end: datetime.date) -> str:
    return f"{start.isoformat()}_{end.isoformat()}"


def _resolve_chunk_path(cache_dir: Path, entry: Dict[str, Any]) -> Path:
    rel = entry.get("path")
    if not rel:
        return cache_dir / "missing"
    return Path(cache_dir) / rel


def _cached_entry_valid(cache_dir: Path, entry: Dict[str, Any]) -> bool:
    path = _resolve_chunk_path(cache_dir, entry)
    if not path.exists():
        return False
    expected = entry.get("checksum")
    if not expected:
        return False
    try:
        return sha256_file(path) == expected
    except OSError:
        return False


def _read_cached_frame(path: Path) -> pd.DataFrame:
    suffix = path.suffix.lower()
    if suffix in (".parquet", ".pq"):
        try:
            return pd.read_parquet(path)
        except ImportError as exc:  # pragma: no cover
            raise FetchError(
                "Reading parquet cache requires pyarrow (pip install -r scripts/requirements-data.txt)"
            ) from exc
    if suffix == ".csv":
        return pd.read_csv(path)
    raise FetchError(f"Unsupported cached chunk format: {path}")


def _write_cached_frame(
    frame: pd.DataFrame,
    cache_dir: Path,
    season: int,
    month: int,
    start: datetime.date,
    end: datetime.date,
) -> Tuple[Path, str]:
    """Writes a chunk as Parquet when pyarrow is installed, else CSV."""
    target_dir = cache_dir / f"season={season}" / f"month={month:02d}"
    target_dir.mkdir(parents=True, exist_ok=True)
    stem = f"chunk_{start.isoformat()}_{end.isoformat()}"
    parquet_path = target_dir / f"{stem}.parquet"
    csv_path = target_dir / f"{stem}.csv"
    try:
        frame.to_parquet(parquet_path, index=False)
        if csv_path.exists():
            csv_path.unlink()
        return parquet_path, "parquet"
    except Exception:
        frame.to_csv(csv_path, index=False)
        if parquet_path.exists():
            try:
                parquet_path.unlink()
            except OSError:
                pass
        return csv_path, "csv"


def _normalize_team_filters(team_ids: Optional[Sequence[Any]]) -> List[str]:
    if not team_ids:
        return []
    out: List[str] = []
    for raw in team_ids:
        key = str(raw).strip().upper()
        if not key:
            continue
        out.append(TEAM_ID_TO_ABBR.get(key, key))
    return sorted(set(out))


def filter_frame(
    frame: pd.DataFrame,
    team_ids: Optional[Sequence[Any]] = None,
    player_ids: Optional[Sequence[Any]] = None,
) -> pd.DataFrame:
    """Applies local team/player filters after a Savant chunk fetch."""
    out = frame
    teams = _normalize_team_filters(team_ids)
    if teams and len(out):
        mask = pd.Series(False, index=out.index)
        for col in ("home_team", "away_team"):
            if col in out.columns:
                mask |= out[col].astype(str).str.upper().isin(teams)
        if "pitcher" in out.columns:
            # Also match if a pitcher belongs to a filtered team via roster? Not
            # available here; rely on home/away team columns.
            pass
        out = out.loc[mask].copy()
    if player_ids and len(out):
        ids = {str(int(x)) for x in player_ids}
        mask = pd.Series(False, index=out.index)
        for col in ("pitcher", "batter"):
            if col in out.columns:
                col_vals = pd.to_numeric(out[col], errors="coerce").fillna(-1).astype("int64").astype(str)
                mask |= col_vals.isin(ids)
        out = out.loc[mask].copy()
    return out.reset_index(drop=True)


def _default_fetch(
    start_date: str,
    end_date: str,
    *,
    team_ids: Optional[Sequence[Any]] = None,
    player_ids: Optional[Sequence[Any]] = None,
    timeout: float = 30.0,
) -> pd.DataFrame:
    """Default network fetch: pybaseball first, direct Savant CSV fallback."""
    # Lazy import so tests/offline use never require the optional dependency.
    pybaseball_error = None
    try:
        import pybaseball  # type: ignore

        return pybaseball.statcast(
            start_dt=start_date,
            end_dt=end_date,
            verbose=False,
        )
    except ImportError:
        pass
    except Exception as exc:
        # Fall through to the direct CSV endpoint, preserving error detail.
        pybaseball_error = exc

    try:
        import requests  # type: ignore

        teams = _normalize_team_filters(team_ids)
        player_types = ("pitcher", "batter") if teams else ("pitcher",)
        frames: List[pd.DataFrame] = []
        for player_type in player_types:
            params = {
                "all": "true",
                "type": "details",
                "player_type": player_type,
                "game_date_gt": start_date,
                "game_date_lt": end_date,
                "hfGT": "R|",
                "min_pitches": "0",
                "min_results": "0",
                "group_by": "name",
                "sort_col": "pitches",
                "player_event_sort": "h_launch_speed",
                "sort_order": "desc",
                "min_pas": "0",
            }
            if teams:
                params["hfTeam"] = "|".join(teams) + "|"
            resp = requests.get(
                SAVANT_CSV_URL,
                params=params,
                timeout=timeout,
                headers={"User-Agent": "MLB-Baseball-Simulation/1.0"},
            )
            resp.raise_for_status()
            text = resp.text.lstrip("\ufeff")
            if not text.strip():
                raise FetchError("Savant CSV response was empty")
            df = pd.read_csv(io.StringIO(text))
            if len(df) >= 25000:
                print(
                    f"WARNING: Savant CSV returned {len(df)} rows for "
                    f"{start_date}..{end_date} (player_type={player_type}); "
                    f"response may be truncated at the 25,000-row cap. Use a smaller --chunk-days.",
                    file=sys.stderr,
                )
            frames.append(df)
        combined = pd.concat(frames, ignore_index=True) if len(frames) > 1 else frames[0]
        dedup_cols = [c for c in ("game_pk", "at_bat_number", "pitch_number") if c in combined.columns]
        if len(dedup_cols) == 3 and len(combined):
            combined = combined.drop_duplicates(subset=dedup_cols).reset_index(drop=True)
        return combined
    except ImportError as exc:
        detail = f" (pybaseball error: {pybaseball_error})" if pybaseball_error else ""
        raise FetchError(
            "Neither pybaseball nor requests is installed; install scripts/requirements-data.txt"
            + detail
        ) from exc


def _call_fetch_with_retries(
    fetch_fn: Callable[..., pd.DataFrame],
    start_date: str,
    end_date: str,
    *,
    max_retries: int = DEFAULT_MAX_RETRIES,
    backoff_seconds: float = DEFAULT_BACKOFF_SECONDS,
    sleep_fn: Callable[[float], None] = time.sleep,
    fetch_kwargs: Optional[Dict[str, Any]] = None,
) -> pd.DataFrame:
    attempts = max(0, int(max_retries)) + 1
    last_error: Optional[Exception] = None
    for attempt in range(attempts):
        try:
            frame = fetch_fn(start_date, end_date, **(fetch_kwargs or {}))
            if frame is None:
                raise FetchError("Fetch returned no data frame")
            validated = validate_raw_frame(frame)
            return validated
        except Exception as exc:
            last_error = exc
            if attempt < attempts - 1:
                sleep_fn(backoff_seconds * (2 ** attempt))
    raise FetchError(
        f"Failed to fetch Statcast chunk {start_date}..{end_date} after {attempts} attempt(s): {last_error}"
    ) from last_error


def _utc_now_iso(now_fn: Optional[Callable[[], datetime.datetime]] = None) -> str:
    if now_fn is not None:
        value = now_fn()
    else:
        value = datetime.datetime.now(datetime.timezone.utc)
    if isinstance(value, datetime.datetime):
        return value.isoformat()
    return str(value)


def fetch_statcast(
    start_date: Any,
    end_date: Any,
    *,
    cache_dir: Any = DEFAULT_CACHE_DIR,
    chunk_days: int = DEFAULT_CHUNK_DAYS,
    refresh: bool = False,
    offline: bool = False,
    team_ids: Optional[Sequence[Any]] = None,
    player_ids: Optional[Sequence[Any]] = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
    backoff_seconds: float = DEFAULT_BACKOFF_SECONDS,
    fetch_fn: Optional[Callable[..., pd.DataFrame]] = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    now_fn: Optional[Callable[[], datetime.datetime]] = None,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """
    Fetches/caches Statcast chunks for an inclusive date range.

    Returns (combined_raw_frame, manifest). Network is only invoked for chunks
    missing from cache (or when ``refresh=True``), and never when ``offline``.
    """
    cache_path = Path(cache_dir)
    cache_path.mkdir(parents=True, exist_ok=True)
    chunks = iter_date_chunks(start_date, end_date, chunk_days=chunk_days)
    manifest = load_manifest(cache_path)
    entries_by_key = {_chunk_key(_parse_date(e["start_date"]), _parse_date(e["end_date"])): e for e in manifest.get("chunks", [])}

    now = _utc_now_iso(now_fn)
    if not manifest.get("created_at"):
        manifest["created_at"] = now
    manifest["schema_version"] = SCHEMA_VERSION
    manifest["source"] = "baseball_savant_statcast"

    fetch_impl = fetch_fn or _default_fetch
    frames: List[pd.DataFrame] = []
    reused_count = 0
    fetched_count = 0

    for start, end, season, month in chunks:
        key = _chunk_key(start, end)
        existing = entries_by_key.get(key)
        if not refresh and existing and _cached_entry_valid(cache_path, existing):
            frames.append(_read_cached_frame(_resolve_chunk_path(cache_path, existing)))
            reused_count += 1
            continue

        if offline:
            raise OfflineCacheMiss(
                f"Offline cache miss for chunk {start.isoformat()}..{end.isoformat()} "
                f"(cache_dir={cache_path})"
            )

        fetch_kwargs = (
            {"team_ids": team_ids, "player_ids": player_ids}
            if fetch_fn is None
            else {}
        )
        frame = _call_fetch_with_retries(
            fetch_impl,
            start.isoformat(),
            end.isoformat(),
            max_retries=max_retries,
            backoff_seconds=backoff_seconds,
            sleep_fn=sleep_fn,
            fetch_kwargs=fetch_kwargs,
        )
        frame = filter_frame(frame, team_ids=team_ids, player_ids=player_ids)
        file_path, fmt = _write_cached_frame(frame, cache_path, season, month, start, end)
        checksum = sha256_file(file_path)
        relative = file_path.relative_to(cache_path).as_posix()
        entry = {
            "key": key,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "season": season,
            "month": month,
            "path": relative,
            "format": fmt,
            "row_count": int(len(frame)),
            "checksum": checksum,
            "schema_version": SCHEMA_VERSION,
            "source": "baseball_savant_statcast",
            "fetched_at": _utc_now_iso(now_fn),
            "query": {
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "team_ids": _normalize_team_filters(team_ids),
                "player_ids": [int(p) for p in (player_ids or [])],
            },
        }
        entries_by_key[key] = entry
        frames.append(frame)
        fetched_count += 1

    manifest["chunks"] = [
        entries_by_key[key]
        for key in sorted(entries_by_key.keys())
    ]
    manifest["updated_at"] = _utc_now_iso(now_fn)
    save_manifest(cache_path, manifest)

    combined = (
        pd.concat(frames, ignore_index=True, sort=False)
        if frames
        else pd.DataFrame()
    )
    return combined, manifest


def load_cached_statcast(cache_dir: Any = DEFAULT_CACHE_DIR, verify: bool = True) -> pd.DataFrame:
    """Loads all cached chunks described by the manifest (or scans the folder)."""
    cache_path = Path(cache_dir)
    manifest = load_manifest(cache_path)
    entries = manifest.get("chunks", [])
    frames: List[pd.DataFrame] = []
    if entries:
        for entry in entries:
            path = _resolve_chunk_path(cache_path, entry)
            if verify and not _cached_entry_valid(cache_path, entry):
                raise FetchError(
                    f"Cached chunk failed integrity check: {path}"
                )
            frames.append(_read_cached_frame(path))
    elif cache_path.exists():
        for pattern in ("**/*.parquet", "**/*.csv"):
            for path in sorted(cache_path.glob(pattern)):
                frames.append(_read_cached_frame(path))
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True, sort=False)


def season_windows(seasons: Sequence[int], today: Optional[datetime.date] = None) -> List[Tuple[str, str]]:
    """Returns regular-season fetch windows (approx. Mar 20 - Nov 15) per season."""
    today = today or datetime.date.today()
    windows: List[Tuple[str, str]] = []
    for year in seasons:
        start = datetime.date(int(year), 3, 20)
        end = datetime.date(int(year), 11, 15)
        if start > today:
            continue
        if end > today:
            end = today
        windows.append((start.isoformat(), end.isoformat()))
    return windows


def _parse_seasons(value: str) -> List[int]:
    years = []
    for part in str(value).split(","):
        part = part.strip()
        if not part:
            continue
        try:
            years.append(int(part))
        except ValueError as exc:
            raise FetchError(f"Invalid season year: {part}") from exc
    if not years:
        raise FetchError("No seasons provided")
    return sorted(set(years))


def _parse_int_list(value: Optional[str]) -> Optional[List[int]]:
    if not value:
        return None
    out = []
    for part in str(value).split(","):
        part = part.strip()
        if part:
            out.append(int(part))
    return out or None


def _parse_str_list(value: Optional[str]) -> Optional[List[str]]:
    if not value:
        return None
    return [part.strip() for part in str(value).split(",") if part.strip()] or None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Fetch raw Statcast data into a chunk cache.")
    parser.add_argument("--start-date", default=None)
    parser.add_argument("--end-date", default=None)
    parser.add_argument("--seasons", default=DEFAULT_SEASONS)
    parser.add_argument("--team-ids", default=None, help="Comma-separated team abbreviations or ids (e.g. NYY,147)")
    parser.add_argument("--player-ids", default=None)
    parser.add_argument("--chunk-days", type=int, default=DEFAULT_CHUNK_DAYS)
    parser.add_argument("--cache-dir", default=str(DEFAULT_CACHE_DIR))
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--max-retries", type=int, default=DEFAULT_MAX_RETRIES)
    parser.add_argument("--backoff-seconds", type=float, default=DEFAULT_BACKOFF_SECONDS)
    args = parser.parse_args(argv)

    team_ids = _parse_str_list(args.team_ids)
    player_ids = _parse_int_list(args.player_ids)

    if bool(args.start_date) != bool(args.end_date):
        raise SystemExit("Provide both --start-date and --end-date together.")

    if args.start_date and args.end_date:
        windows = [(args.start_date, args.end_date)]
    else:
        windows = season_windows(_parse_seasons(args.seasons))
        if not windows:
            raise SystemExit("No fetchable season windows (all seasons are in the future).")

    all_frames: List[pd.DataFrame] = []
    last_manifest: Dict[str, Any] = {}
    for start, end in windows:
        frame, manifest = fetch_statcast(
            start,
            end,
            cache_dir=args.cache_dir,
            chunk_days=args.chunk_days,
            refresh=args.refresh,
            offline=args.offline,
            team_ids=team_ids,
            player_ids=player_ids,
            max_retries=args.max_retries,
            backoff_seconds=args.backoff_seconds,
        )
        all_frames.append(frame)
        last_manifest = manifest
    combined = pd.concat(all_frames, ignore_index=True, sort=False) if all_frames else pd.DataFrame()
    print(
        f"Statcast fetch complete: {len(combined)} rows across "
        f"{len(last_manifest.get('chunks', []))} cached chunk(s) in {args.cache_dir}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
