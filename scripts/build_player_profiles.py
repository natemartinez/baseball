#!/usr/bin/env python3
"""
Build Statcast-derived player profiles.

Reads cached raw Statcast chunks (CSV or Parquet), normalizes them, extracts
league baselines and per-player features, and writes
backend/database/statcast_profiles.json. Does not modify seed_data.json or the
runtime database.
"""

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent
SCRIPT_DIR = Path(__file__).resolve().parent
for path in (str(ROOT_DIR), str(SCRIPT_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

from statcast.profiles import (  # noqa: E402
    DEFAULT_THRESHOLDS,
    build_profiles,
    load_raw_statcast,
    write_profiles_artifact,
)

DEFAULT_OUT = ROOT_DIR / "backend" / "database" / "statcast_profiles.json"
DEFAULT_ROSTER = ROOT_DIR / "backend" / "database" / "latest_rosters.json"
DEFAULT_SEED = ROOT_DIR / "backend" / "database" / "seed_data.json"
DEFAULT_CACHE_DIR = ROOT_DIR / "data" / "raw" / "statcast"


def _load_json(path: Optional[Any]) -> Optional[Dict[str, Any]]:
    if not path:
        return None
    p = Path(path)
    if not p.exists():
        return None
    with open(p, "r", encoding="utf-8") as fh:
        return json.load(fh)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build Statcast player profiles.")
    parser.add_argument(
        "--input",
        action="append",
        default=None,
        help="Raw Statcast CSV/Parquet file or directory (repeatable). Defaults to cache dir.",
    )
    parser.add_argument("--cache-dir", default=str(DEFAULT_CACHE_DIR))
    parser.add_argument("--roster", default=str(DEFAULT_ROSTER))
    parser.add_argument("--seed", default=str(DEFAULT_SEED))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--start-date", default=None)
    parser.add_argument("--end-date", default=None)
    parser.add_argument("--min-pitch-type-pitches", type=int, default=DEFAULT_THRESHOLDS["min_pitch_type_pitches"])
    parser.add_argument("--min-pitcher-pitches", type=int, default=DEFAULT_THRESHOLDS["min_pitcher_pitches"])
    parser.add_argument("--min-batter-pa", type=int, default=DEFAULT_THRESHOLDS["min_batter_pa"])
    parser.add_argument("--min-zone-bip", type=int, default=DEFAULT_THRESHOLDS["min_zone_bip"])
    parser.add_argument("--zone-shrink-k", type=int, default=DEFAULT_THRESHOLDS["zone_shrink_k"])
    parser.add_argument("--generated-at", default=None, help="Override generated_at for deterministic builds")
    args = parser.parse_args(argv)

    raw, meta = load_raw_statcast(args.input, cache_dir=args.cache_dir)
    if raw.empty:
        raise SystemExit(
            f"No Statcast input rows found (cache dir: {args.cache_dir}). "
            "Run scripts/fetch_statcast.py first or pass --input."
        )

    roster_data = _load_json(args.roster)
    seed_players = (_load_json(args.seed) or {}).get("players", [])
    thresholds = {
        "min_pitch_type_pitches": args.min_pitch_type_pitches,
        "min_pitcher_pitches": args.min_pitcher_pitches,
        "min_batter_pa": args.min_batter_pa,
        "min_zone_bip": args.min_zone_bip,
        "zone_shrink_k": args.zone_shrink_k,
    }
    artifact = build_profiles(
        raw,
        roster_data=roster_data,
        seed_players=seed_players,
        thresholds=thresholds,
        generated_at=args.generated_at,
        start_date=args.start_date,
        end_date=args.end_date,
        provenance=meta,
    )
    output = write_profiles_artifact(artifact, args.out)
    meta_summary = artifact.get("profiles_meta", {})
    print(f"Wrote {output}")
    print(
        "Players: {total} (statcast={statcast}, fallback={fallback}); rows={rows}; PAs={pa}".format(
            total=meta_summary.get("total_players"),
            statcast=meta_summary.get("statcast_players"),
            fallback=meta_summary.get("fallback_players"),
            rows=artifact.get("row_count"),
            pa=artifact.get("pa_count"),
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
