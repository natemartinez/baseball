"""Fetch/cache/manifest/offline/retry tests with mocked network."""

import datetime
import json
import os
from pathlib import Path

import pandas as pd
import pytest

from scripts.fetch_statcast import (
    FetchError,
    OfflineCacheMiss,
    fetch_statcast,
    iter_date_chunks,
    load_cached_statcast,
    load_manifest,
    sha256_file,
)
from scripts.statcast.schema import SCHEMA_VERSION

FIXED_NOW = lambda: datetime.datetime(2026, 5, 2, 12, 0, tzinfo=datetime.timezone.utc)  # noqa: E731


def _mock_fetch(savant_raw):
    calls = []

    def fetch(start_date, end_date):
        calls.append((start_date, end_date))
        return savant_raw.copy()

    return fetch, calls


def test_iter_date_chunks_respects_month_boundaries():
    chunks = iter_date_chunks("2026-04-28", "2026-06-03", chunk_days=10)
    assert [(s.isoformat(), e.isoformat()) for s, e, _, _ in chunks] == [
        ("2026-04-28", "2026-04-30"),
        ("2026-05-01", "2026-05-10"),
        ("2026-05-11", "2026-05-20"),
        ("2026-05-21", "2026-05-30"),
        ("2026-05-31", "2026-05-31"),
        ("2026-06-01", "2026-06-03"),
    ]
    assert [(season, month) for _, _, season, month in chunks] == [
        (2026, 4),
        (2026, 5),
        (2026, 5),
        (2026, 5),
        (2026, 5),
        (2026, 6),
    ]
    with pytest.raises(ValueError):
        iter_date_chunks("2026-05-10", "2026-05-01")
    with pytest.raises(FetchError):
        iter_date_chunks("bad-date", "2026-05-01")


def test_fetch_writes_chunks_manifest_and_checksums(tmp_path, savant_raw):
    fetch_fn, calls = _mock_fetch(savant_raw)
    frame, manifest = fetch_statcast(
        "2026-05-01",
        "2026-05-20",
        cache_dir=tmp_path,
        chunk_days=10,
        fetch_fn=fetch_fn,
        now_fn=FIXED_NOW,
    )
    assert len(calls) == 2
    assert len(frame) == len(savant_raw) * 2
    assert manifest["schema_version"] == SCHEMA_VERSION
    assert manifest["source"] == "baseball_savant_statcast"
    assert manifest["created_at"] == "2026-05-02T12:00:00+00:00"
    assert manifest["updated_at"] == "2026-05-02T12:00:00+00:00"
    entries = manifest["chunks"]
    assert len(entries) == 2
    for entry in entries:
        assert entry["schema_version"] == SCHEMA_VERSION
        assert entry["row_count"] == len(savant_raw)
        assert entry["season"] == 2026
        assert entry["month"] == 5
        assert entry["source"] == "baseball_savant_statcast"
        assert entry["fetched_at"] == "2026-05-02T12:00:00+00:00"
        path = tmp_path / entry["path"]
        assert path.exists()
        assert entry["path"].startswith("season=2026/month=05/")
        assert entry["checksum"] == sha256_file(path)
        assert entry["format"] in ("parquet", "csv")
        assert entry["query"]["start_date"] == entry["start_date"]
    manifest_path = tmp_path / "manifest.json"
    assert manifest_path.exists()
    on_disk = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert on_disk["chunks"] == entries


def test_fetch_resume_uses_cache_and_refresh_refetches(tmp_path, savant_raw):
    fetch_fn, calls = _mock_fetch(savant_raw)
    first, first_manifest = fetch_statcast(
        "2026-05-01",
        "2026-05-10",
        cache_dir=tmp_path,
        chunk_days=10,
        fetch_fn=fetch_fn,
        now_fn=FIXED_NOW,
    )
    assert len(calls) == 1

    def must_not_fetch(start, end):
        raise AssertionError("cached chunk should not hit the network")

    second, second_manifest = fetch_statcast(
        "2026-05-01",
        "2026-05-10",
        cache_dir=tmp_path,
        chunk_days=10,
        fetch_fn=must_not_fetch,
        now_fn=FIXED_NOW,
    )
    assert len(second) == len(first)
    assert second_manifest["chunks"][0]["checksum"] == first_manifest["chunks"][0]["checksum"]

    third, third_manifest = fetch_statcast(
        "2026-05-01",
        "2026-05-10",
        cache_dir=tmp_path,
        chunk_days=10,
        refresh=True,
        fetch_fn=fetch_fn,
        now_fn=FIXED_NOW,
    )
    assert len(calls) == 2
    assert len(third) == len(savant_raw)
    assert third_manifest["chunks"][0]["fetched_at"] == "2026-05-02T12:00:00+00:00"


def test_fetch_offline_uses_cache_and_rejects_misses(tmp_path, savant_raw):
    fetch_fn, _ = _mock_fetch(savant_raw)
    fetch_statcast(
        "2026-05-01",
        "2026-05-05",
        cache_dir=tmp_path,
        chunk_days=5,
        fetch_fn=fetch_fn,
        now_fn=FIXED_NOW,
    )
    cached, manifest = fetch_statcast(
        "2026-05-01",
        "2026-05-05",
        cache_dir=tmp_path,
        chunk_days=5,
        offline=True,
        fetch_fn=lambda *a, **k: (_ for _ in ()).throw(AssertionError("offline should not fetch")),
        now_fn=FIXED_NOW,
    )
    assert len(cached) == len(savant_raw)
    assert len(manifest["chunks"]) == 1

    with pytest.raises(OfflineCacheMiss):
        fetch_statcast(
            "2026-05-06",
            "2026-05-07",
            cache_dir=tmp_path,
            chunk_days=5,
            offline=True,
            fetch_fn=lambda *a, **k: savant_raw,
        )


def test_corrupted_cache_is_detected_and_offline_refuses(tmp_path, savant_raw):
    fetch_fn, _ = _mock_fetch(savant_raw)
    _, manifest = fetch_statcast(
        "2026-05-01",
        "2026-05-05",
        cache_dir=tmp_path,
        chunk_days=5,
        fetch_fn=fetch_fn,
        now_fn=FIXED_NOW,
    )
    entry = manifest["chunks"][0]
    target = tmp_path / entry["path"]
    target.write_bytes(b"corrupted cache bytes")
    with pytest.raises(OfflineCacheMiss):
        fetch_statcast(
            "2026-05-01",
            "2026-05-05",
            cache_dir=tmp_path,
            chunk_days=5,
            offline=True,
            fetch_fn=lambda *a, **k: savant_raw,
        )
    with pytest.raises(FetchError):
        load_cached_statcast(tmp_path, verify=True)


def test_fetch_retries_with_exponential_backoff(tmp_path, savant_raw):
    calls = []
    sleeps = []

    def flaky(start_date, end_date):
        calls.append((start_date, end_date))
        if len(calls) < 3:
            raise ConnectionError("transient network error")
        return savant_raw.copy()

    frame, manifest = fetch_statcast(
        "2026-05-01",
        "2026-05-01",
        cache_dir=tmp_path,
        chunk_days=1,
        fetch_fn=flaky,
        sleep_fn=sleeps.append,
        max_retries=2,
        backoff_seconds=0.5,
        now_fn=FIXED_NOW,
    )
    assert len(calls) == 3
    assert sleeps == [0.5, 1.0]
    assert len(frame) == len(savant_raw)
    assert len(manifest["chunks"]) == 1


def test_fetch_rejects_empty_and_malformed_responses(tmp_path, savant_raw):
    calls = []

    def empty_fetch(start, end):
        calls.append((start, end))
        return pd.DataFrame()

    with pytest.raises(FetchError) as exc:
        fetch_statcast(
            "2026-05-01",
            "2026-05-01",
            cache_dir=tmp_path,
            chunk_days=1,
            fetch_fn=empty_fetch,
            sleep_fn=lambda _: None,
            max_retries=1,
        )
    assert len(calls) == 2
    assert "Failed to fetch Statcast chunk" in str(exc.value)

    malformed_calls = []

    def malformed_fetch(start, end):
        malformed_calls.append((start, end))
        return savant_raw.drop(columns=["pfx_x"])

    with pytest.raises(FetchError):
        fetch_statcast(
            "2026-05-01",
            "2026-05-01",
            cache_dir=tmp_path,
            chunk_days=1,
            fetch_fn=malformed_fetch,
            sleep_fn=lambda _: None,
            max_retries=0,
        )
    assert len(malformed_calls) == 1


def test_fetch_applies_team_and_player_filters(tmp_path, savant_raw):
    fetch_fn, _ = _mock_fetch(savant_raw)
    frame, manifest = fetch_statcast(
        "2026-05-01",
        "2026-05-01",
        cache_dir=tmp_path,
        chunk_days=1,
        player_ids=[900001],
        fetch_fn=fetch_fn,
        now_fn=FIXED_NOW,
    )
    assert set(frame["pitcher"].unique()) == {900001}
    assert len(frame) == 20
    entry = manifest["chunks"][0]
    assert entry["row_count"] == 20
    assert entry["query"]["player_ids"] == [900001]

    frame2, _ = fetch_statcast(
        "2026-05-02",
        "2026-05-02",
        cache_dir=tmp_path,
        chunk_days=1,
        team_ids=["NYM"],
        fetch_fn=fetch_fn,
        now_fn=FIXED_NOW,
    )
    # Fixture rows all have NYM as one of the two teams; filter keeps all rows.
    assert len(frame2) == len(savant_raw)


def test_load_cached_statcast_round_trip(tmp_path, savant_raw):
    fetch_fn, _ = _mock_fetch(savant_raw)
    fetch_statcast(
        "2026-05-01",
        "2026-05-02",
        cache_dir=tmp_path,
        chunk_days=1,
        fetch_fn=fetch_fn,
        now_fn=FIXED_NOW,
    )
    cached = load_cached_statcast(tmp_path)
    assert len(cached) == len(savant_raw) * 2
    assert load_manifest(tmp_path)["chunks"][0]["schema_version"] == SCHEMA_VERSION


@pytest.mark.skipif(
    os.environ.get("RUN_LIVE_DATA_TESTS") != "1",
    reason="Live Savant fetch test is opt-in via RUN_LIVE_DATA_TESTS=1",
)
def test_live_fetch_smoke(tmp_path):
    frame, manifest = fetch_statcast(
        "2026-05-01",
        "2026-05-01",
        cache_dir=tmp_path,
        chunk_days=1,
        max_retries=0,
    )
    assert len(frame) > 0
    assert len(manifest["chunks"]) == 1
    assert manifest["chunks"][0]["row_count"] == len(frame)
