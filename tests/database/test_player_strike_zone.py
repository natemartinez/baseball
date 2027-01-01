"""Unit tests for Player per-batter strike zone bounds and zone_xwoba hydration."""

import pytest

from backend.engine.models import player as player_module
from backend.engine.models.player import Player


def test_strike_zone_constants_defined():
    assert player_module.DEFAULT_SZ_BOT == 1.50
    assert player_module.DEFAULT_SZ_TOP == 3.50
    assert player_module.SZ_MIN_FT == 0.5
    assert player_module.SZ_MAX_FT == 5.5
    assert player_module.SZ_BOT_HEIGHT_RATIO == 0.270
    assert player_module.SZ_TOP_HEIGHT_RATIO == 0.535


def test_explicit_bounds_override_vitals_and_height():
    p = Player(
        name="Aaron Judge",
        sz_bot=1.82,
        sz_top=3.61,
        vitals={
            "strike_zone_bottom": 1.778,
            "strike_zone_top": 3.523,
            "height": "6' 7\"",
        },
    )
    assert p.get_strike_zone_bounds() == (1.82, 3.61)


def test_vitals_bounds_resolve_when_explicit_bounds_none():
    p = Player(
        name="Juan Soto",
        vitals={
            "strike_zone_bottom": 1.665,
            "strike_zone_top": 3.299,
            "height": "6' 2\"",
        },
    )
    assert p.get_strike_zone_bounds() == (1.665, 3.299)


@pytest.mark.parametrize(
    "sz_bot,sz_top",
    [
        (None, 3.6),
        (1.6, None),
        (0.0, 3.6),
        (0.5, 3.5),
        (1.5, 5.5),
        (1.5, 5.6),
        (3.0, 3.0),
        (3.4, 3.1),
        (float("nan"), 3.5),
        (1.5, float("inf")),
        (True, 3.5),
        (1.5, False),
        ("invalid", 3.5),
        (1.5, "invalid"),
    ],
)
def test_partial_or_invalid_explicit_pair_falls_back_together_to_vitals(sz_bot, sz_top):
    p = Player(
        name="Fallback Test",
        sz_bot=sz_bot,
        sz_top=sz_top,
        vitals={
            "strike_zone_bottom": 1.70,
            "strike_zone_top": 3.40,
            "height": "6' 2\"",
        },
    )
    assert p.get_strike_zone_bounds() == (1.70, 3.40)


@pytest.mark.parametrize(
    "vitals",
    [
        {"strike_zone_bottom": None, "strike_zone_top": 3.45, "height": "6' 7\""},
        {"strike_zone_bottom": 1.70, "strike_zone_top": None, "height": "6' 7\""},
        {"strike_zone_bottom": 0.0, "strike_zone_top": 3.45, "height": "6' 7\""},
        {"strike_zone_bottom": 3.45, "strike_zone_top": 3.45, "height": "6' 7\""},
        {"strike_zone_bottom": 1.70, "strike_zone_top": 5.60, "height": "6' 7\""},
        {"strike_zone_bottom": float("nan"), "strike_zone_top": 3.45, "height": "6' 7\""},
        {"strike_zone_bottom": True, "strike_zone_top": 3.45, "height": "6' 7\""},
        {"strike_zone_bottom": "bad", "strike_zone_top": 3.45, "height": "6' 7\""},
    ],
)
def test_partial_or_invalid_vitals_pair_falls_back_together_to_height(vitals):
    p = Player(name="Tall Batter", vitals=vitals)
    # 6'7" = 79 inches -> (round(79/12 * 0.270, 3), round(79/12 * 0.535, 3))
    assert p.get_strike_zone_bounds() == (
        round((79 / 12.0) * 0.270, 3),
        round((79 / 12.0) * 0.535, 3),
    )


def test_height_fallback_computes_rounded_bounds():
    short_batter = Player(name="Short Batter", vitals={"height": "5' 8\""})
    expected_bot = round((68 / 12.0) * 0.270, 3)
    expected_top = round((68 / 12.0) * 0.535, 3)
    assert short_batter.get_strike_zone_bounds() == (expected_bot, expected_top)


def test_missing_all_sources_returns_default_bounds():
    bare = Player(name="Bare Player")
    assert bare.get_strike_zone_bounds() == (1.50, 3.50)

    bad_height = Player(name="Bad Height", vitals={"height": 0})
    assert bad_height.get_strike_zone_bounds() == (1.50, 3.50)


def test_zone_xwoba_accepts_explicit_dict_and_list_preserves_zero():
    p_dict = Player(
        name="Dict Batter",
        zone_xwoba={"heart": 0.425, "chase-away": 0.0},
    )
    assert p_dict.zone_xwoba == {"heart": 0.425, "chase-away": 0.0}

    p_from_list = Player.from_dict(
        {
            "name": "List Batter",
            "zone_xwoba": [
                {"zone": "heart", "xwoba": 0.410},
                {"zone": 7, "name": "lower-in", "xwoba": 0.0},
                {"zone": "middle-in", "slg_multiplier": 1.45, "slugging": 0.580},
            ],
        }
    )
    assert p_from_list.zone_xwoba == {"heart": 0.410, "lower-in": 0.0}


def test_zone_xwoba_ignores_legacy_slg_entries_and_leaves_zones_untouched():
    p_legacy_list = Player.from_dict(
        {
            "name": "Legacy List Batter",
            "hot_zones": [
                {"zone": 4, "name": "middle-in", "slg_multiplier": 1.45},
                {"zone": 5, "name": "heart", "slugging": 0.580},
            ],
        }
    )
    assert p_legacy_list.zone_xwoba == {}
    assert p_legacy_list.zones == {"middle-in": 0.58, "heart": 0.58}

    p_legacy_dict = Player.from_dict(
        {
            "name": "Legacy Dict Batter",
            "hot_zones": {"heart": 0.620, "lower-away": 0.210},
        }
    )
    assert p_legacy_dict.zone_xwoba == {}
    assert p_legacy_dict.zones == {"heart": 0.620, "lower-away": 0.210}

    p_zones_only = Player.from_dict(
        {
            "name": "Zones Dict Batter",
            "zones": {"heart": 0.550},
        }
    )
    assert p_zones_only.zone_xwoba == {}
    assert p_zones_only.zones == {"heart": 0.550}


def test_to_dict_and_from_dict_roundtrip_bounds_and_zone_xwoba():
    original = Player(
        name="Roundtrip Batter",
        sz_bot=1.78,
        sz_top=3.52,
        zone_xwoba={"heart": 0.440, "chase-high": 0.0},
    )
    serialized = original.to_dict()
    assert serialized["zone_xwoba"] == {"heart": 0.440, "chase-high": 0.0}
    assert serialized["sz_bot"] == 1.78
    assert serialized["sz_top"] == 3.52

    rehydrated = Player.from_dict(serialized)
    assert rehydrated.get_strike_zone_bounds() == (1.78, 3.52)
    assert rehydrated.zone_xwoba == {"heart": 0.440, "chase-high": 0.0}
