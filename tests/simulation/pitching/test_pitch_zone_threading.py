"""Tests for per-batter strike zone threading across pitching, practice mode, and matchup."""

import random
import pytest

from backend.engine.game_engine.geometry.gameday_math import (
    CHASE_BORDER_FT,
    ZONE_X_MAX,
    ZONE_X_MIN,
    classify_gameday_zone,
    is_rulebook_strike,
)
from backend.engine.game_modes.practice_mode import (
    PracticeDeliveryBuilder,
    PracticeModeController,
)
from backend.engine.models.player import Player
from backend.engine.pitching_engine.engine import PitchingEngine
from backend.engine.pitching_engine.pitch_execution.calculations import (
    calculate_pitch_delivery,
)
from backend.engine.pitching_engine.pitch_selection.intent import (
    resolve_target_intent,
    sample_waste_target,
)
from backend.engine.pitching_engine.pitch_selection.matchup import (
    evaluate_platoon_and_arsenal,
)
from backend.engine.pitching_engine.pitch_selection.selection import select_pitch
from backend.engine.pitching_engine.pitch_selection.strategy import PitchStrategy
from backend.engine.pitching_engine.pitcher_info.pitch_objects import PitchArsenal


TALL_BOUNDS = (1.78, 3.52)
SHORT_BOUNDS = (1.45, 3.00)


def _make_pitcher(throws: str = "R") -> Player:
    return Player.from_dict(
        {
            "id": 101,
            "name": "Test Pitcher",
            "position": "P",
            "vitals": {"throws": throws},
            "ratings": {"command": 99, "velocity": 95, "stamina": 90, "stuff": 80},
            "pitch_arsenal": [
                {
                    "name": "4-Seam Fastball",
                    "category": "Fastball",
                    "velocity_mph": 95.0,
                    "spin_rpm": 2350,
                    "usage_pct": 0.60,
                    "command": 99,
                },
                {
                    "name": "Slider",
                    "category": "Breaking",
                    "velocity_mph": 85.0,
                    "spin_rpm": 2650,
                    "usage_pct": 0.40,
                    "command": 99,
                },
            ],
        }
    )


def _make_batter(
    batter_id: int = 201,
    name: str = "Test Batter",
    bats: str = "R",
    sz_bot: float = 1.50,
    sz_top: float = 3.50,
    **extra,
) -> Player:
    payload = {
        "id": batter_id,
        "name": name,
        "position": "OF",
        "vitals": {"bats": bats},
        "ratings": {"power": 75, "contact": 75, "vision": 75, "speed": 60},
        "sz_bot": sz_bot,
        "sz_top": sz_top,
    }
    payload.update(extra)
    return Player.from_dict(payload)


class TestCalculatePitchDeliveryZoneBounds:
    def test_zero_radius_execution_uses_per_batter_bounds(self):
        # High pitch at z=3.45: strike for tall batter, ball for short batter
        tall = calculate_pitch_delivery(
            target_x=0.0,
            target_z=3.45,
            command_rating=95.0,
            pitch_count=1,
            precomputed_max_radius_in=0.0,
            precomputed_sigma=0.0,
            sz_bot=TALL_BOUNDS[0],
            sz_top=TALL_BOUNDS[1],
        )
        short = calculate_pitch_delivery(
            target_x=0.0,
            target_z=3.45,
            command_rating=95.0,
            pitch_count=1,
            precomputed_max_radius_in=0.0,
            precomputed_sigma=0.0,
            sz_bot=SHORT_BOUNDS[0],
            sz_top=SHORT_BOUNDS[1],
        )
        assert tall["is_strike"] is True
        assert tall["realized_zone_cat"] == classify_gameday_zone(0.0, 3.45, *TALL_BOUNDS)
        assert short["is_strike"] is False
        assert short["realized_zone_cat"] == classify_gameday_zone(0.0, 3.45, *SHORT_BOUNDS)

        # Low pitch at z=1.60: strike for short batter, ball for tall batter
        tall_low = calculate_pitch_delivery(
            target_x=0.0,
            target_z=1.60,
            command_rating=95.0,
            pitch_count=1,
            precomputed_max_radius_in=0.0,
            precomputed_sigma=0.0,
            sz_bot=TALL_BOUNDS[0],
            sz_top=TALL_BOUNDS[1],
        )
        short_low = calculate_pitch_delivery(
            target_x=0.0,
            target_z=1.60,
            command_rating=95.0,
            pitch_count=1,
            precomputed_max_radius_in=0.0,
            precomputed_sigma=0.0,
            sz_bot=SHORT_BOUNDS[0],
            sz_top=SHORT_BOUNDS[1],
        )
        assert tall_low["is_strike"] is False
        assert short_low["is_strike"] is True

    def test_normal_execution_uses_per_batter_bounds(self):
        # z=2.90 is HEART under default [1.50, 3.50], SHADOW under short [1.45, 3.00]
        # With command=99 and PERFECT timing, miss is < 1.56 in (< 0.13 ft), keeping z near 2.90
        tall = calculate_pitch_delivery(
            target_x=0.0,
            target_z=3.48,
            command_rating=99.0,
            pitch_count=1,
            timing_tier="PERFECT",
            timing_label="PERFECT!",
            rng=random.Random(12),
            sz_bot=TALL_BOUNDS[0],
            sz_top=TALL_BOUNDS[1],
        )
        short = calculate_pitch_delivery(
            target_x=0.0,
            target_z=3.48,
            command_rating=99.0,
            pitch_count=1,
            timing_tier="PERFECT",
            timing_label="PERFECT!",
            rng=random.Random(12),
            sz_bot=SHORT_BOUNDS[0],
            sz_top=SHORT_BOUNDS[1],
        )
        assert tall["realized_x"] == pytest.approx(short["realized_x"])
        assert tall["realized_z"] == pytest.approx(short["realized_z"])
        assert tall["is_strike"] is is_rulebook_strike(
            tall["realized_x"], tall["realized_z"], *TALL_BOUNDS
        )
        assert short["is_strike"] is is_rulebook_strike(
            short["realized_x"], short["realized_z"], *SHORT_BOUNDS
        )
        assert tall["is_strike"] is True
        assert short["is_strike"] is False
        assert tall["realized_zone_cat"] == classify_gameday_zone(
            tall["realized_x"], tall["realized_z"], *TALL_BOUNDS
        )
        assert short["realized_zone_cat"] == classify_gameday_zone(
            short["realized_x"], short["realized_z"], *SHORT_BOUNDS
        )


class TestIntentPerBatterBounds:
    def test_sample_waste_target_respects_tall_and_short_bounds(self):
        tall_extreme = (2.40, 4.40)
        short_extreme = (1.10, 2.60)

        tall_side_zs = []
        tall_high_zs = []
        short_low_zs = []

        for seed in range(60):
            rng = random.Random(seed)
            tx, tz, tcat = sample_waste_target(
                rng=rng, sz_bot=tall_extreme[0], sz_top=tall_extreme[1]
            )
            assert tcat == "WASTE"
            assert classify_gameday_zone(tx, tz, *tall_extreme) == "WASTE"
            if tx < ZONE_X_MIN or tx > ZONE_X_MAX:
                tall_side_zs.append(tz)
            elif tz > tall_extreme[1]:
                tall_high_zs.append(tz)

            rng_s = random.Random(seed)
            sx, sz, scat = sample_waste_target(
                rng=rng_s, sz_bot=short_extreme[0], sz_top=short_extreme[1]
            )
            assert scat == "WASTE"
            assert classify_gameday_zone(sx, sz, *short_extreme) == "WASTE"
            if sz < short_extreme[0]:
                short_low_zs.append(sz)

        # Side waste targets span [bot, top], so tall batter side waste rises above default 3.50
        assert any(z > 3.50 for z in tall_side_zs)
        assert all(tall_extreme[0] <= z <= tall_extreme[1] for z in tall_side_zs)
        # High waste targets sit > CHASE_BORDER_FT above tall sz_top
        assert tall_high_zs and all(z > tall_extreme[1] + CHASE_BORDER_FT for z in tall_high_zs)
        # Low waste targets sit > CHASE_BORDER_FT below short sz_bot
        assert short_low_zs and all(z < short_extreme[0] - CHASE_BORDER_FT for z in short_low_zs)

    def test_resolve_target_intent_scales_zones_and_mirrors_batter_side(self):
        tall_intent = resolve_target_intent(
            recommended_zone="upper-in",
            balls=0,
            strikes=0,
            target_zone="upper-in",
            rng=random.Random(7),
            sz_bot=TALL_BOUNDS[0],
            sz_top=TALL_BOUNDS[1],
            batter_side="R",
        )
        short_intent = resolve_target_intent(
            recommended_zone="upper-in",
            balls=0,
            strikes=0,
            target_zone="upper-in",
            rng=random.Random(7),
            sz_bot=SHORT_BOUNDS[0],
            sz_top=SHORT_BOUNDS[1],
            batter_side="L",
        )
        tall_row_h = (TALL_BOUNDS[1] - TALL_BOUNDS[0]) / 3.0
        short_row_h = (SHORT_BOUNDS[1] - SHORT_BOUNDS[0]) / 3.0

        assert TALL_BOUNDS[1] - tall_row_h <= tall_intent.target_z <= TALL_BOUNDS[1]
        assert SHORT_BOUNDS[1] - short_row_h <= short_intent.target_z <= SHORT_BOUNDS[1]
        # RHB upper-in is negative X; LHB upper-in is mirrored positive X
        assert tall_intent.target_x < 0.0
        assert short_intent.target_x > 0.0

        # Custom target classifies against per-batter bounds
        custom_short = resolve_target_intent(
            recommended_zone="heart",
            balls=0,
            strikes=0,
            custom_target={"x": 0.0, "z": 2.90},
            sz_bot=SHORT_BOUNDS[0],
            sz_top=SHORT_BOUNDS[1],
        )
        assert custom_short.intended_zone_cat == "SHADOW"

        # STRIKE / CHASE / WASTE intents classify against per-batter bounds
        chase_lhb = resolve_target_intent(
            recommended_zone="heart",
            balls=0,
            strikes=2,
            pitch_intent="CHASE",
            rng=random.Random(3),
            sz_bot=TALL_BOUNDS[0],
            sz_top=TALL_BOUNDS[1],
            batter_side="L",
        )
        assert chase_lhb.intended_zone_cat == "CHASE"
        if chase_lhb.nominal_zone == "chase-away":
            assert chase_lhb.target_x < 0.0

        waste_tall = resolve_target_intent(
            recommended_zone="heart",
            balls=0,
            strikes=2,
            pitch_intent="WASTE",
            rng=random.Random(5),
            sz_bot=2.20,
            sz_top=4.20,
        )
        assert waste_tall.intended_zone_cat == "WASTE"
        assert classify_gameday_zone(waste_tall.target_x, waste_tall.target_z, 2.20, 4.20) == "WASTE"


class TestSelectionAndEngineThreading:
    def test_select_pitch_and_engine_thread_batter_bounds_and_side(self):
        pitcher = _make_pitcher("R")
        tall_rhb = _make_batter(201, "Tall RHB", "R", *TALL_BOUNDS)
        short_lhb = _make_batter(202, "Short LHB", "L", *SHORT_BOUNDS)

        tall_engine = PitchingEngine(pitcher, tall_rhb, rng=random.Random(10))
        short_engine = PitchingEngine(pitcher, short_lhb, rng=random.Random(10))

        tall_sel = select_pitch(
            tall_engine.strategy,
            tall_engine.arsenal,
            balls=0,
            strikes=0,
            target_zone="upper-away",
            rng=random.Random(10),
        )
        short_sel = select_pitch(
            short_engine.strategy,
            short_engine.arsenal,
            balls=0,
            strikes=0,
            target_zone="upper-away",
            rng=random.Random(10),
        )
        # RHB upper-away is +X; LHB upper-away is -X
        assert tall_sel.target_intent.target_x > 0.0
        assert short_sel.target_intent.target_x < 0.0
        # Tall upper third is > 2.94 ft, short upper third is <= 3.00 ft
        assert tall_sel.target_intent.target_z >= 2.94
        assert short_sel.target_intent.target_z <= 3.00

        # End-to-end PitchingEngine.execute_pitch uses batter bounds for strike check
        tall_deliv = tall_engine.execute_pitch(
            balls=0,
            strikes=0,
            custom_target={"x": 0.0, "z": 3.48},
            timing_tier="PERFECT",
            timing_label="PERFECT!",
        )
        short_deliv = short_engine.execute_pitch(
            balls=0,
            strikes=0,
            custom_target={"x": 0.0, "z": 3.48},
            timing_tier="PERFECT",
            timing_label="PERFECT!",
        )
        assert tall_deliv["is_strike"] is True
        assert short_deliv["is_strike"] is False

    def test_select_pitch_uses_bats_over_handedness_for_two_way_or_pitcher_batter(self):
        pitcher = _make_pitcher("R")
        arsenal = PitchArsenal.extract_from_pitcher(pitcher)
        lhb_rhp = Player(
            id=203,
            name="Two-Way Player",
            throws="R",
            bats="L",
            sz_bot=TALL_BOUNDS[0],
            sz_top=TALL_BOUNDS[1],
        )
        assert lhb_rhp.handedness == "R"
        assert lhb_rhp.bats == "L"

        strategy = PitchStrategy(pitcher, lhb_rhp, rng=random.Random(10), arsenal=arsenal)
        selection = select_pitch(
            strategy,
            arsenal,
            balls=0,
            strikes=0,
            target_zone="upper-away",
            rng=random.Random(10),
        )
        # LHB upper-away is mirrored to negative X (despite throws/handedness == 'R')
        assert selection.target_intent.target_x < 0.0


class TestPracticeModeZoneThreading:
    def test_practice_delivery_builder_uses_batter_bounds(self):
        pitcher = _make_pitcher("R")
        arsenal = PitchArsenal.extract_from_pitcher(pitcher)
        tall_batter = _make_batter(201, "Tall", "R", *TALL_BOUNDS)
        short_batter = _make_batter(202, "Short", "R", *SHORT_BOUNDS)

        tall_deliv = PracticeDeliveryBuilder.build(
            pitcher=pitcher,
            arsenal=arsenal,
            pitch_name="4-Seam Fastball",
            custom_target={"x": 0.0, "z": 3.45},
            batter=tall_batter,
        )
        short_deliv = PracticeDeliveryBuilder.build(
            pitcher=pitcher,
            arsenal=arsenal,
            pitch_name="4-Seam Fastball",
            custom_target={"x": 0.0, "z": 3.45},
            batter=short_batter,
        )
        assert tall_deliv["is_strike"] is True
        assert tall_deliv["realized_zone_cat"] == classify_gameday_zone(0.0, 3.45, *TALL_BOUNDS)
        assert short_deliv["is_strike"] is False
        assert short_deliv["realized_zone_cat"] == classify_gameday_zone(0.0, 3.45, *SHORT_BOUNDS)

    def test_practice_mode_controller_passes_active_batter_bounds(self):
        pitcher = _make_pitcher("R")
        arsenal = PitchArsenal.extract_from_pitcher(pitcher)
        short_batter = _make_batter(202, "Short", "R", *SHORT_BOUNDS)
        tall_batter = _make_batter(201, "Tall", "R", *TALL_BOUNDS)

        class _PracticeGameStub:
            def __init__(self, active_batter):
                self._batter = active_batter
                self.captured = None

            def current_pitcher_obj(self):
                return pitcher

            def current_batter_obj(self):
                return self._batter

            def get_pitcher_arsenal(self, _pitcher):
                return arsenal

            def throw_pitch(self, **kwargs):
                self.captured = kwargs
                return kwargs

        short_stub = _PracticeGameStub(short_batter)
        short_ctrl = PracticeModeController(short_stub)
        short_ctrl.is_active = True
        short_ctrl.throw_pitch(
            pitch_name="4-Seam Fastball",
            custom_target={"x": 0.0, "z": 3.45},
        )
        assert short_stub.captured["delivery"]["is_strike"] is False
        assert short_stub.captured["delivery"]["realized_zone_cat"] == classify_gameday_zone(
            0.0, 3.45, *SHORT_BOUNDS
        )

        tall_stub = _PracticeGameStub(tall_batter)
        tall_ctrl = PracticeModeController(tall_stub)
        tall_ctrl.is_active = True
        tall_ctrl.throw_pitch(
            pitch_name="4-Seam Fastball",
            custom_target={"x": 0.0, "z": 3.45},
        )
        assert tall_stub.captured["delivery"]["is_strike"] is True
        assert tall_stub.captured["delivery"]["realized_zone_cat"] == classify_gameday_zone(
            0.0, 3.45, *TALL_BOUNDS
        )


class TestMatchupZoneXwobaNormalization:
    def test_dict_shaped_zone_xwoba_classifies_hot_cold_and_neutral(self):
        pitcher = _make_pitcher("R")
        batter = {
            "id": 301,
            "name": "Dict Batter",
            "vitals": {"bats": "R"},
            "zone_xwoba": {
                "heart": 0.420,
                "upper-in": 0.360,
                "lower-away": 0.240,
                "chase-low": 0.270,
                "middle-in": 0.315,
            },
        }
        plan = evaluate_platoon_and_arsenal(pitcher, batter)
        assert set(plan.hot_zones) == {"heart", "upper-in"}
        assert set(plan.cold_zones) == {"lower-away", "chase-low"}
        assert "middle-in" not in plan.hot_zones
        assert "middle-in" not in plan.cold_zones
        assert "middle-away" not in plan.cold_zones

    def test_list_shaped_zone_xwoba_normalizes_identically_to_dict(self):
        pitcher = _make_pitcher("R")
        list_batter = {
            "id": 302,
            "name": "List Batter",
            "vitals": {"bats": "R"},
            "zones": [
                {"zone": 5, "name": "heart", "xwoba": 0.420},
                {"zone": "upper-in", "xwoba": 0.360},
                {"zone": 9, "xwoba": 0.240},
                {"zone": "chase-low", "xwoba": 0.270},
            ],
        }
        plan = evaluate_platoon_and_arsenal(pitcher, list_batter)
        assert set(plan.hot_zones) == {"heart", "upper-in"}
        assert set(plan.cold_zones) == {"lower-away", "chase-low"}

    def test_legacy_slg_only_entries_fall_back_to_neutral_0315(self):
        pitcher = _make_pitcher("R")
        legacy_list_batter = {
            "id": 303,
            "name": "Legacy List Batter",
            "vitals": {"bats": "R"},
            "hot_zones": [
                {"zone": 5, "name": "heart", "slg_multiplier": 1.6},
                {"zone": 9, "name": "lower-away", "slg_multiplier": 0.5},
            ],
        }
        legacy_dict_batter = {
            "id": 304,
            "name": "Legacy Dict Batter",
            "vitals": {"bats": "R"},
            "hot_zones": {"heart": 0.650, "lower-away": 0.210},
        }
        for b in (legacy_list_batter, legacy_dict_batter):
            plan = evaluate_platoon_and_arsenal(pitcher, b)
            assert plan.hot_zones == []
            assert plan.cold_zones == []
            assert plan.recommended_attack_zone == "lower-away"


class TestPitchOrchestratorZoneThreading:
    def test_live_orchestrator_computes_batter_relative_actual_zone_name(self):
        from backend.engine.game_engine.orchestration.pitch_orchestrator import (
            PitchFlowOrchestrator,
        )

        pitcher = _make_pitcher("R")
        tall_lhb = _make_batter(204, "Tall LHB", "L", sz_bot=2.20, sz_top=4.20)
        short_rhb = _make_batter(205, "Short RHB", "R", sz_bot=1.20, sz_top=2.70)

        # +X (+0.55) is inside for LHB; z=2.40 is in the lower third of [2.20, 4.20] -> lower-in
        lhb_orch = PitchFlowOrchestrator(rng=random.Random(11))
        lhb_res = lhb_orch.start_pitch(
            pitcher=pitcher,
            batter=tall_lhb,
            balls=0,
            strikes=0,
            outs=0,
            runners=(False, False, False),
            situation="EMPTY_NEUTRAL",
            pitch_count=1,
            custom_target={"x": 0.55, "z": 2.40},
            timing_tier="PERFECT",
            timing_label="PERFECT!",
        )
        assert lhb_res["delivery"]["is_strike"] is True
        assert lhb_res["actual_zone_name"] == "lower-in"
        assert lhb_res["pending"].actual_zone_name == "lower-in"
        assert lhb_res["pitch_details"]["actual_zone"] == "lower-in"

        # Same (+0.55, 2.40) for short RHB ([1.20, 2.70]): +X is away, z=2.40 is upper third -> upper-away
        rhb_orch = PitchFlowOrchestrator(rng=random.Random(11))
        rhb_res = rhb_orch.start_pitch(
            pitcher=pitcher,
            batter=short_rhb,
            balls=0,
            strikes=0,
            outs=0,
            runners=(False, False, False),
            situation="EMPTY_NEUTRAL",
            pitch_count=1,
            custom_target={"x": 0.55, "z": 2.40},
            timing_tier="PERFECT",
            timing_label="PERFECT!",
        )
        assert rhb_res["delivery"]["is_strike"] is True
        assert rhb_res["actual_zone_name"] == "upper-away"
        assert rhb_res["pending"].actual_zone_name == "upper-away"
        assert rhb_res["pitch_details"]["actual_zone"] == "upper-away"

        # Ball at +X (+1.00, 2.40) for LHB resolves to chase-in (vs chase-away for RHB)
        lhb_chase_orch = PitchFlowOrchestrator(rng=random.Random(11))
        lhb_chase = lhb_chase_orch.start_pitch(
            pitcher=pitcher,
            batter=tall_lhb,
            balls=0,
            strikes=0,
            outs=0,
            runners=(False, False, False),
            situation="EMPTY_NEUTRAL",
            pitch_count=1,
            custom_target={"x": 1.00, "z": 2.40},
            timing_tier="PERFECT",
            timing_label="PERFECT!",
        )
        assert lhb_chase["delivery"]["is_strike"] is False
        assert lhb_chase["actual_zone_name"] == "chase-in"
        assert lhb_chase["pitch_details"]["actual_zone"] == "chase-in"
