"""Unit tests for per-batter strike zone geometry and batter_side mirroring."""

import ast
import math
import random
from pathlib import Path

import pytest

from backend.engine.game_engine.geometry import (
    CHASE_BORDER_FT,
    SHADOW_BORDER_FT,
    StrikeZone,
    ZONE_CENTERS,
    ZONE_X_MAX,
    ZONE_X_MIN,
    ZONE_Z_BOT,
    ZONE_Z_TOP,
    classify_gameday_zone,
    get_zone_nominal_target,
    get_zone_target_bounds,
    is_rulebook_strike,
    nearest_zone_name,
    resolve_zone_bounds,
    sample_zone_target,
)
from backend.engine.game_engine.geometry.gameday_math import BALL_RADIUS_FT, ZONE_TARGET_BOUNDS

ALL_ZONES = tuple(ZONE_CENTERS.keys())
INNER_ZONES = tuple(name for name in ALL_ZONES if not name.startswith("chase-"))
CHASE_ZONES = tuple(name for name in ALL_ZONES if name.startswith("chase-"))


def test_gameday_math_remains_pure_stdlib():
    """gameday_math.py must import only Python stdlib modules (zero Player imports)."""
    path = Path(__file__).resolve().parents[3] / "backend/engine/game_engine/geometry/gameday_math.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported.add(node.module.split(".")[0])
    assert imported <= {"math", "random", "typing"}


class TestResolveZoneBounds:
    def test_defaults_and_valid_pairs(self):
        assert resolve_zone_bounds() == (ZONE_Z_BOT, ZONE_Z_TOP)
        assert resolve_zone_bounds(None, None) == (1.50, 3.50)
        assert resolve_zone_bounds(1.78, 3.52) == (1.78, 3.52)
        assert resolve_zone_bounds(1.45, 3.00) == (1.45, 3.00)
        assert resolve_zone_bounds(1, 4) == (1.0, 4.0)
        assert resolve_zone_bounds(0.51, 5.49) == (0.51, 5.49)

    @pytest.mark.parametrize(
        "sz_bot,sz_top",
        [
            (1.78, None),
            (None, 3.52),
            (0.0, 3.50),
            (1.50, 0.0),
            (0.0, 0.0),
            (True, 3.50),
            (1.50, False),
            (False, True),
            ("abc", 3.50),
            (1.50, "xyz"),
            (float("nan"), 3.50),
            (1.50, float("inf")),
            (float("-inf"), 3.50),
            (3.50, 3.50),
            (3.60, 3.40),
            (0.50, 3.50),
            (1.50, 5.50),
            (0.40, 3.50),
            (1.50, 5.60),
        ],
    )
    def test_invalid_or_partial_bounds_fall_back_as_pair(self, sz_bot, sz_top):
        assert resolve_zone_bounds(sz_bot, sz_top) == (ZONE_Z_BOT, ZONE_Z_TOP)


class TestPerBatterRulebookAndZoneClassification:
    def test_judge_vs_short_batter_strike_calls(self):
        judge = (1.78, 3.52)
        short = (1.45, 3.00)

        # z = 1.60: inside short batter's zone, more than a ball radius below Judge's knees
        assert is_rulebook_strike(0.0, 1.60, *short) is True
        assert is_rulebook_strike(0.0, 1.60, *judge) is False

        # z = 3.45: inside Judge's zone, well above short batter's top
        assert is_rulebook_strike(0.0, 3.45, *judge) is True
        assert is_rulebook_strike(0.0, 3.45, *short) is False

        # Rulebook ball-radius touch honors per-batter top/bot
        assert is_rulebook_strike(0.0, 3.00 + BALL_RADIUS_FT - 1e-4, *short) is True
        assert is_rulebook_strike(0.0, 3.00 + BALL_RADIUS_FT + 1e-4, *short) is False

    def test_dynamic_heart_band_shifts_to_inner_50_percent(self):
        # Short batter: [1.45, 3.00] -> h = 1.55 -> HEART z in [1.8375, 2.6125]
        s_bot, s_top = 1.45, 3.00
        assert classify_gameday_zone(0.0, 1.8375, s_bot, s_top) == "HEART"
        assert classify_gameday_zone(0.0, 2.6125, s_bot, s_top) == "HEART"
        assert classify_gameday_zone(0.0, 1.8374, s_bot, s_top) == "SHADOW"
        assert classify_gameday_zone(0.0, 2.6126, s_bot, s_top) == "SHADOW"
        # z = 2.90 is HEART under default [1.50, 3.50], but SHADOW for short batter
        assert classify_gameday_zone(0.0, 2.90) == "HEART"
        assert classify_gameday_zone(0.0, 2.90, s_bot, s_top) == "SHADOW"

        # Tall batter (Judge): [1.78, 3.52] -> h = 1.74 -> HEART z in [2.215, 3.085]
        j_bot, j_top = 1.78, 3.52
        assert classify_gameday_zone(0.0, 2.215, j_bot, j_top) == "HEART"
        assert classify_gameday_zone(0.0, 3.085, j_bot, j_top) == "HEART"
        # z = 2.05 is HEART under default, SHADOW for Judge
        assert classify_gameday_zone(0.0, 2.05) == "HEART"
        assert classify_gameday_zone(0.0, 2.05, j_bot, j_top) == "SHADOW"
        # z = 3.05 is SHADOW under default, HEART for Judge
        assert classify_gameday_zone(0.0, 3.05) == "SHADOW"
        assert classify_gameday_zone(0.0, 3.05, j_bot, j_top) == "HEART"

        # SHADOW / CHASE / WASTE shift with bot & top
        assert classify_gameday_zone(0.0, s_top + SHADOW_BORDER_FT + 0.01, s_bot, s_top) == "CHASE"
        assert classify_gameday_zone(0.0, s_top + CHASE_BORDER_FT + 0.01, s_bot, s_top) == "WASTE"


class TestDefaultParity:
    def test_defaults_match_150_350_rhb_identically(self):
        for zone in ALL_ZONES:
            nom_default = get_zone_nominal_target(zone)
            nom_explicit = get_zone_nominal_target(zone, sz_bot=1.50, sz_top=3.50, batter_side="R")
            assert nom_default == nom_explicit
            assert (nom_default[0], nom_default[1]) == ZONE_CENTERS[zone]

            bounds_default = get_zone_target_bounds(zone)
            bounds_explicit = get_zone_target_bounds(zone, sz_bot=1.50, sz_top=3.50, batter_side="R")
            assert bounds_default == bounds_explicit == ZONE_TARGET_BOUNDS[zone]

        for x, z in [(0.0, 2.50), (-0.70, 3.50), (0.90, 1.40), (-1.20, 2.50), (0.0, 4.30)]:
            assert is_rulebook_strike(x, z) == is_rulebook_strike(x, z, 1.50, 3.50)
            assert classify_gameday_zone(x, z) == classify_gameday_zone(x, z, 1.50, 3.50)
            for strike in (True, False):
                assert nearest_zone_name(strike, x, z) == nearest_zone_name(
                    strike, x, z, sz_bot=1.50, sz_top=3.50, batter_side="R"
                )


class TestBatterSideMirroringAndVerticalScaling:
    @pytest.mark.parametrize("side", ["L", "l", "LHB", " left "])
    def test_left_batter_mirrors_x_in_nominal_bounds_and_nearest(self, side):
        # Nominal targets
        ux_r, uz_r, _ = get_zone_nominal_target("upper-in", batter_side="R")
        ux_l, uz_l, _ = get_zone_nominal_target("upper-in", batter_side=side)
        assert ux_r < 0
        assert ux_l == pytest.approx(-ux_r)
        assert uz_l == pytest.approx(uz_r)

        ax_r, _, _ = get_zone_nominal_target("upper-away", batter_side="R")
        ax_l, _, _ = get_zone_nominal_target("upper-away", batter_side=side)
        assert ax_r > 0
        assert ax_l == pytest.approx(-ax_r)

        cx_in_l, _, cat_in_l = get_zone_nominal_target("chase-in", batter_side=side)
        cx_away_l, _, cat_away_l = get_zone_nominal_target("chase-away", batter_side=side)
        assert cx_in_l > 0 and cat_in_l == "CHASE"
        assert cx_away_l < 0 and cat_away_l == "CHASE"

        # Target bounds mirror [x_min, x_max] -> [-x_max, -x_min]
        for zone in ALL_ZONES:
            r_bounds = get_zone_target_bounds(zone, batter_side="R")
            l_bounds = get_zone_target_bounds(zone, batter_side=side)
            assert l_bounds[0] == pytest.approx(-r_bounds[1])
            assert l_bounds[1] == pytest.approx(-r_bounds[0])
            assert l_bounds[2] == pytest.approx(r_bounds[2])
            assert l_bounds[3] == pytest.approx(r_bounds[3])

        # nearest_zone_name swaps inside/away for LHB
        assert nearest_zone_name(True, 0.55, 3.15, batter_side="R") == "upper-away"
        assert nearest_zone_name(True, 0.55, 3.15, batter_side=side) == "upper-in"
        assert nearest_zone_name(True, -0.55, 3.15, batter_side=side) == "upper-away"
        assert nearest_zone_name(False, 1.05, 2.50, batter_side="R") == "chase-away"
        assert nearest_zone_name(False, 1.05, 2.50, batter_side=side) == "chase-in"
        assert nearest_zone_name(False, -1.05, 2.50, batter_side=side) == "chase-away"

        # Default / right / switch / None do not flip X
        for right_side in ("R", "r", "RHB", "S", "", None):
            assert get_zone_nominal_target("upper-in", batter_side=right_side)[0] < 0
            assert get_zone_nominal_target("upper-away", batter_side=right_side)[0] > 0

        # Deterministic Random instance works in sample_zone_target
        sx, sz, _ = sample_zone_target(
            "upper-in", rng=random.Random(42), sz_bot=1.45, sz_top=3.00, batter_side="L"
        )
        assert sx > 0
        assert is_rulebook_strike(sx, sz, sz_bot=1.45, sz_top=3.00) is True

    @pytest.mark.parametrize("sz_bot,sz_top", [(1.45, 3.00), (1.78, 3.52)])
    def test_vertical_scaling_bounds_and_sampling(self, sz_bot, sz_top):
        row_h = (sz_top - sz_bot) / 3.0

        # Inner thirds partition [sz_bot, sz_top]
        lower_b = get_zone_target_bounds("lower-middle", sz_bot=sz_bot, sz_top=sz_top)
        middle_b = get_zone_target_bounds("heart", sz_bot=sz_bot, sz_top=sz_top)
        upper_b = get_zone_target_bounds("upper-middle", sz_bot=sz_bot, sz_top=sz_top)
        assert lower_b[2:] == pytest.approx((sz_bot, sz_bot + row_h))
        assert middle_b[2:] == pytest.approx((sz_bot + row_h, sz_top - row_h))
        assert upper_b[2:] == pytest.approx((sz_top - row_h, sz_top))

        # Every sampled aim inside inner zones is a strike in [sz_bot, sz_top]
        for zone in INNER_ZONES:
            for u in (0.0, 0.5, 1.0):
                x, z, _ = sample_zone_target(
                    zone, rng=lambda v=u: v, sz_bot=sz_bot, sz_top=sz_top, batter_side="L"
                )
                assert is_rulebook_strike(x, z, sz_bot=sz_bot, sz_top=sz_top) is True

        # Chase zones sit strictly outside shadow band and classify as CHASE
        for zone in CHASE_ZONES:
            nx, nz, ncat = get_zone_nominal_target(zone, sz_bot=sz_bot, sz_top=sz_top, batter_side="L")
            assert ncat == "CHASE", (zone, nx, nz, sz_bot, sz_top)
            assert is_rulebook_strike(nx, nz, sz_bot=sz_bot, sz_top=sz_top) is False

            for u in (0.05, 0.5, 0.95):
                sx, sz, scat = sample_zone_target(
                    zone, rng=lambda v=u: v, sz_bot=sz_bot, sz_top=sz_top, batter_side="L"
                )
                assert scat == "CHASE", (zone, sx, sz, sz_bot, sz_top)
                assert is_rulebook_strike(sx, sz, sz_bot=sz_bot, sz_top=sz_top) is False


class TestStrikeZoneWrappers:
    def test_strike_zone_forwards_bounds_and_batter_side(self):
        sz = StrikeZone()
        assert sz.is_strike(0.0, 1.60, sz_bot=1.78, sz_top=3.52) is False
        assert sz.is_strike(0.0, 1.60, sz_bot=1.45, sz_top=3.00) is True
        assert sz.classify_zone(0.0, 2.90, sz_bot=1.45, sz_top=3.00) == "SHADOW"
        assert sz.get_target_coords("upper-in", sz_bot=1.45, sz_top=3.00, batter_side="L")[0] > 0
        tx, tz, tcat = sz.get_zone_nominal_target("chase-high", sz_bot=1.45, sz_top=3.00, batter_side="L")
        assert tx == pytest.approx(0.0)
        assert tz == pytest.approx(3.35)
        assert tcat == "CHASE"
