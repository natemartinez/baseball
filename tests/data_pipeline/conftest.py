from __future__ import annotations

from pathlib import Path
import json
import sys
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    import pandas as pd

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "savant_sample.csv"


@pytest.fixture
def savant_fixture_path() -> Path:
    return FIXTURE_PATH


@pytest.fixture
def savant_raw() -> "pd.DataFrame":
    pd = pytest.importorskip("pandas")
    return pd.read_csv(FIXTURE_PATH)


@pytest.fixture
def canonical(savant_raw) -> "pd.DataFrame":
    pytest.importorskip("pandas")
    from scripts.statcast.normalize import normalize_statcast

    return normalize_statcast(savant_raw)


@pytest.fixture
def test_roster():
    return {
        "fetched_at": "2026-05-02T00:00:00+00:00",
        "source": "https://statsapi.mlb.com",
        "teams": {
            "NYY": {
                "all_players": [
                    {
                        "mlb_id": 900001,
                        "name": "Righty, Test",
                        "team": "NYY",
                        "jersey_number": "12",
                        "position": "P",
                        "is_pitcher": True,
                        "bats": "R",
                        "throws": "R",
                        "season_stats": {"gamesStarted": 20},
                    },
                    {
                        "mlb_id": 900101,
                        "name": "Batter, Right",
                        "team": "NYY",
                        "jersey_number": "24",
                        "position": "RF",
                        "is_pitcher": False,
                        "bats": "R",
                        "throws": "R",
                        "season_stats": {"gamesPlayed": 100, "stolenBases": 5},
                    },
                ]
            },
            "NYM": {
                "all_players": [
                    {
                        "mlb_id": 900002,
                        "name": "Lefty, Test",
                        "team": "NYM",
                        "jersey_number": "45",
                        "position": "P",
                        "is_pitcher": True,
                        "bats": "L",
                        "throws": "L",
                        "season_stats": {"gamesStarted": 0},
                    },
                    {
                        "mlb_id": 900102,
                        "name": "Batter, Left",
                        "team": "NYM",
                        "jersey_number": "2",
                        "position": "SS",
                        "is_pitcher": False,
                        "bats": "L",
                        "throws": "R",
                        "season_stats": {"gamesPlayed": 90, "stolenBases": 12},
                    },
                ]
            },
        },
    }


@pytest.fixture
def low_thresholds():
    return {
        "min_pitch_type_pitches": 2,
        "min_pitcher_pitches": 4,
        "min_batter_pa": 3,
        "min_zone_bip": 1,
        "zone_shrink_k": 2,
        "platoon_min_pa": 5,
    }


@pytest.fixture
def seed_players():
    path = ROOT_DIR / "backend" / "database" / "seed_data_2026.json"
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)["players"]
