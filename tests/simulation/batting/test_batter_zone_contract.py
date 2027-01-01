"""Contract tests for per-batter strike zone bounds and zone_xwoba hydration."""

import math
from types import SimpleNamespace

import pytest

from backend.engine.batting_engine import (
    BatterInstanceManager,
    DEFAULT_BATTER_ZONE_XWOBA,
    InGameBatterRatings,
    LEAGUE_AVG_XWOBA,
    normalize_zone_xwoba,
)
from backend.engine.batting_engine import batters as batters_compat
from backend.engine.batting_engine.batter_info import (
    DEFAULT_BATTER_ZONE_XWOBA as SUBPKG_DEFAULT_ZONES,
    LEAGUE_AVG_XWOBA as SUBPKG_LEAGUE_AVG,
    normalize_zone_xwoba as SUBPKG_NORMALIZE,
)
from backend.engine.game_engine.serialization.state_payload import build_state_payload
from backend.engine.models.player import Player

EXPECTED_ZONES = {
    "upper-in",
    "upper-middle",
    "upper-away",
    "middle-in",
    "heart",
    "middle-away",
    "lower-in",
    "lower-middle",
    "lower-away",
    "chase-high",
    "chase-low",
    "chase-in",
    "chase-away",
}


def test_zone_xwoba_constants_and_reexports():
    assert LEAGUE_AVG_XWOBA == 0.315
    assert SUBPKG_LEAGUE_AVG == 0.315
    assert batters_compat.LEAGUE_AVG_XWOBA == 0.315
    assert set(DEFAULT_BATTER_ZONE_XWOBA.keys()) == EXPECTED_ZONES
    assert len(DEFAULT_BATTER_ZONE_XWOBA) == 13
    assert all(val == 0.315 for val in DEFAULT_BATTER_ZONE_XWOBA.values())
    assert SUBPKG_DEFAULT_ZONES == DEFAULT_BATTER_ZONE_XWOBA
    assert SUBPKG_NORMALIZE is normalize_zone_xwoba
    assert batters_compat.normalize_zone_xwoba is normalize_zone_xwoba


def test_normalize_zone_xwoba_defaults_and_preserves_zero():
    assert normalize_zone_xwoba(None) == DEFAULT_BATTER_ZONE_XWOBA
    assert normalize_zone_xwoba({}) == DEFAULT_BATTER_ZONE_XWOBA
    assert normalize_zone_xwoba([]) == DEFAULT_BATTER_ZONE_XWOBA

    result = normalize_zone_xwoba({"heart": 0.0, "chase-away": 0.425})
    assert len(result) == 13
    assert result["heart"] == 0.0
    assert result["chase-away"] == 0.425
    assert result["upper-in"] == 0.315

    # Returns fresh copy, never shares reference with constant.
    result["heart"] = 0.999
    assert DEFAULT_BATTER_ZONE_XWOBA["heart"] == 0.315


def test_normalize_zone_xwoba_clamps_rounds_and_rejects_invalid_values():
    result = normalize_zone_xwoba(
        {
            "heart": -0.15,
            "upper-in": 1.35,
            "upper-middle": 0.3456,
            "upper-away": True,
            "middle-in": False,
            "middle-away": None,
            "lower-in": float("nan"),
            "lower-middle": float("inf"),
            "lower-away": "not-a-number",
            "unknown-zone": 0.500,
        }
    )
    assert result["heart"] == 0.0
    assert result["upper-in"] == 1.0
    assert result["upper-middle"] == 0.346
    for fallback_zone in (
        "upper-away",
        "middle-in",
        "middle-away",
        "lower-in",
        "lower-middle",
        "lower-away",
    ):
        assert result[fallback_zone] == 0.315
    assert "unknown-zone" not in result


def test_normalize_zone_xwoba_list_ignores_legacy_slg_and_invalid_entries():
    result = normalize_zone_xwoba(
        [
            {"name": "heart", "slugging": 0.620, "slg_multiplier": 1.55},
            {"zone": 1, "slg": 0.550},
            {"zone": "middle-in", "xwoba": 0.4126},
            {"zone": 7, "name": "lower-in", "xwoba": 0.0},
            {"zone": 9, "xwoba": 0.285},
            {"zone": "upper-away", "xwoba": True},
            {"zone": "middle-away", "xwoba": None},
            {"zone": "chase-high", "xwoba": math.nan},
        ]
    )
    assert result["heart"] == 0.315
    assert result["upper-in"] == 0.315
    assert result["middle-in"] == 0.413
    assert result["lower-in"] == 0.0
    assert result["lower-away"] == 0.285
    assert result["upper-away"] == 0.315
    assert result["middle-away"] == 0.315
    assert result["chase-high"] == 0.315


def test_in_game_batter_ratings_exposes_bounds_and_zone_xwoba_without_hot_zones():
    ratings = InGameBatterRatings(
        batter_id=7,
        batter_name="Contract Batter",
        handedness="R",
        batter_side="R",
        power=80.0,
        contact=75.0,
        vision=70.0,
        speed=60.0,
        effective_contact=75.0,
        effective_discipline=70.0,
        zone_xwoba={"heart": 0.420},
        sz_bot=1.72,
        sz_top=3.48,
    )
    assert not hasattr(ratings, "hot_zones")
    assert ratings.sz_bot == 1.72
    assert ratings.sz_top == 3.48
    assert ratings.zone_xwoba == {"heart": 0.420}

    serialized = ratings.to_dict()
    assert serialized["sz_bot"] == 1.72
    assert serialized["sz_top"] == 3.48
    assert serialized["zone_xwoba"] == {"heart": 0.420}
    assert "hot_zones" not in serialized


def test_get_adjusted_ratings_calls_player_bounds_once_and_hydrates_zone_xwoba(monkeypatch):
    player = Player(
        id=99,
        name="Aaron Judge",
        position="RF",
        bats="R",
        sz_bot=1.82,
        sz_top=3.61,
        zone_xwoba={"heart": 0.495, "chase-low": 0.0},
        zones={"heart": 0.850},
    )
    calls = 0
    original = player.get_strike_zone_bounds

    def spy_bounds():
        nonlocal calls
        calls += 1
        return original()

    monkeypatch.setattr(player, "get_strike_zone_bounds", spy_bounds)

    ratings = BatterInstanceManager.get_adjusted_ratings(player, pitcher_hand="L")
    assert calls == 1
    assert ratings.sz_bot == 1.82
    assert ratings.sz_top == 3.61
    assert ratings.zone_xwoba["heart"] == 0.495
    assert ratings.zone_xwoba["chase-low"] == 0.0
    assert ratings.zone_xwoba["upper-in"] == 0.315
    assert not hasattr(ratings, "hot_zones")


def test_get_adjusted_ratings_ignores_legacy_slg_zones_on_player_and_dict():
    legacy_player = Player(
        id=10,
        name="Legacy Player",
        zones={"heart": 0.650, "lower-away": 0.200},
    )
    player_ratings = BatterInstanceManager.get_adjusted_ratings(legacy_player)
    assert player_ratings.zone_xwoba == DEFAULT_BATTER_ZONE_XWOBA

    legacy_dict = {
        "id": 11,
        "name": "Legacy Dict",
        "hot_zones": {"heart": 0.650},
        "zones": {"upper-in": 0.590},
    }
    dict_ratings = BatterInstanceManager.get_adjusted_ratings(legacy_dict)
    assert dict_ratings.zone_xwoba == DEFAULT_BATTER_ZONE_XWOBA


@pytest.mark.parametrize(
    "raw_batter,expected_bounds",
    [
        (
            {
                "id": 1,
                "name": "Explicit Pair",
                "sz_bot": 1.80,
                "sz_top": 3.60,
                "vitals": {"strike_zone_bottom": 1.65, "strike_zone_top": 3.35, "height": "5' 10\""},
            },
            (1.80, 3.60),
        ),
        (
            {
                "id": 2,
                "name": "Partial Explicit Falls Back To Vitals",
                "sz_bot": 1.80,
                "sz_top": None,
                "vitals": {"strike_zone_bottom": 1.65, "strike_zone_top": 3.35, "height": "5' 10\""},
            },
            (1.65, 3.35),
        ),
        (
            {
                "id": 3,
                "name": "Invalid Vitals Falls Back To Height",
                "vitals": {"strike_zone_bottom": 0.0, "strike_zone_top": 3.35, "height": "6' 7\""},
            },
            (round((79 / 12.0) * 0.270, 3), round((79 / 12.0) * 0.535, 3)),
        ),
        (
            {"id": 4, "name": "Bare Dict"},
            (1.50, 3.50),
        ),
        (
            None,
            (1.50, 3.50),
        ),
    ],
)
def test_get_adjusted_ratings_dict_and_none_strike_zone_fallbacks(raw_batter, expected_bounds):
    ratings = BatterInstanceManager.get_adjusted_ratings(raw_batter)
    assert (ratings.sz_bot, ratings.sz_top) == expected_bounds


def test_state_payload_emits_bounds_and_zone_xwoba_and_omits_hot_zones():
    batter = Player(
        id=201,
        name="Juan Soto",
        number="22",
        position="RF",
        bats="L",
        sz_bot=1.665,
        sz_top=3.299,
        zone_xwoba={"heart": 0.4444, "chase-away": 0.0},
    )
    pitcher = Player(
        id=101,
        name="Gerrit Cole",
        number="45",
        position="SP",
        throws="R",
    )
    fake_engine = SimpleNamespace(
        inning=1,
        top_bottom="TOP",
        outs=0,
        balls=1,
        strikes=1,
        home_name="Home",
        away_name="Away",
        score={"Home": 0, "Away": 0},
        bases={"first": None, "second": None, "third": None},
        pitch_count_home=5,
        pitch_count_away=0,
        game_over=False,
        winning_team=None,
        is_tie_breaker=False,
        play_log=[],
        last_play_result=None,
        current_pitcher_obj=lambda: pitcher,
        current_batter_obj=lambda: batter,
        current_pitcher_state=lambda: None,
        get_pitcher_stats=lambda _p: {
            "pitches_thrown": 5,
            "strikeouts": 0,
            "walks": 0,
            "hits_allowed": 0,
            "runs_allowed": 0,
        },
        get_pitcher_effective_arsenal=lambda _p: [],
    )

    payload = build_state_payload(fake_engine)
    cb = payload["current_batter"]
    assert cb["sz_bot"] == 1.665
    assert cb["sz_top"] == 3.299
    assert set(cb["zone_xwoba"].keys()) == EXPECTED_ZONES
    assert cb["zone_xwoba"]["heart"] == 0.444
    assert cb["zone_xwoba"]["chase-away"] == 0.0
    assert cb["zone_xwoba"]["upper-in"] == 0.315
    assert "hot_zones" not in cb
