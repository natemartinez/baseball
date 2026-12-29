"""Consolidated Pitch Execution, Handedness Bite, and Pitch Shape Separation tests."""



# --- Pitching Engine Execution ---
from pathlib import Path
import sys
from unittest.mock import patch

from backend.database.db import get_player
from backend.engine.game_engine import GameEngine
from backend.engine.pitching_engine import (
    PitchingEngine,
    PitchStrategy,
    PitcherInstanceManager,
)


def get_test_matchup():
    """Fixture: Returns Nolan McLean (Pitcher) and Aaron Judge (Batter)."""
    p1 = get_player(1)
    p2 = get_player(2)
    mclean = p1 if p1 and p1.is_pitcher else p2
    judge = p2 if p1 and p1.is_pitcher else p1
    assert mclean is not None, "Failed to load Nolan McLean (Pitcher) from DB"
    assert judge is not None, "Failed to load Aaron Judge (Batter) from DB"
    return mclean, judge


def test_pitching_engine_consumes_active_pitcher_state():
    from backend.engine.models.player import Player
    from backend.engine.pitching_engine import PitchingEngine
    from backend.engine.pitching_engine.pitcher_info import ActivePitcherState

    p = Player.from_dict({"id": 1, "name": "Pitcher", "pitch_arsenal": [{"name": "Slider", "velocity_mph": 85.0}]})
    b = Player.from_dict({"id": 2, "name": "Batter"})

    state = PitchingEngine.create_pitcher_state(p)
    assert isinstance(state, ActivePitcherState)

    engine = PitchingEngine(pitcher=state, batter=b)
    assert engine.pitcher_state is state
    assert engine.arsenal is state.arsenal
    assert engine.pitch_arsenal_metrics is state.baseline_metrics
    assert engine.strategy.arsenal_obj is state.arsenal


def test_pitching_engine_legacy_player_backward_compatibility():
    from backend.engine.models.player import Player
    from backend.engine.pitching_engine import PitchingEngine

    p = Player.from_dict({"id": 1, "name": "Pitcher", "pitch_arsenal": [{"name": "4-Seam Fastball", "velocity_mph": 95.0}]})
    b = Player.from_dict({"id": 2, "name": "Batter"})

    engine = PitchingEngine(pitcher=p, batter=b)
    assert hasattr(engine, "pitcher_state")
    assert engine.pitcher_state.pitcher.id == 1
    assert "4-Seam Fastball" in engine.pitch_arsenal_metrics


def test_pitcher_in_game_fatigue_ratings():
    """
    Consolidated Test 1: In-Game Pitcher Rating Adjustments.
    Validates dynamic fatigue curve degradation across pitch counts
    while ensuring the underlying Player domain object remains unmutated.
    """
    mclean, _ = get_test_matchup()
    orig_control = mclean.get_rating("Control", 70.0)

    # Fresh state (low pitch count)
    fresh = PitcherInstanceManager.get_adjusted_ratings(mclean, pitch_count=10)
    assert fresh.pitch_count == 10
    assert fresh.base_command == orig_control
    assert fresh.fatigue_pct < 10.0

    # Fatigued state (high pitch count)
    fatigued = PitcherInstanceManager.get_adjusted_ratings(mclean, pitch_count=90)
    assert fatigued.pitch_count == 90
    assert fatigued.effective_stamina < fresh.effective_stamina
    assert fatigued.effective_command < fresh.effective_command
    assert fatigued.fatigue_pct > fresh.fatigue_pct

    # Non-mutation guarantee
    assert mclean.get_rating("Control", 70.0) == orig_control


def test_pitch_arsenal_and_strategy_leverage():
    """
    Consolidated Test 2: Pitch Arsenal & Tactical Count Leverage.
    (Merged from the former pitch strategy tests)
    Validates arsenal extraction and count-dependent pitch weight adaptation
    across First Pitch, Ahead 2 Strikes, Behind, Full Count, and Double Play.
    """
    mclean, judge = get_test_matchup()
    strategy = PitchStrategy(pitcher=mclean, batter=judge)

    # Repertoire validation
    assert len(strategy.pitch_arsenal) >= 4
    pitch_names = [p["name"] for p in strategy.pitch_arsenal]
    assert any(p in ("4-Seam Fastball", "Four-Seam Fastball") for p in pitch_names)

    # Tactical count leverage scenarios
    scenarios = [
        # (balls, strikes, dp, expected_leverage, expected_rec_zone)
        (0, 0, False, "FIRST_PITCH", "lower-away"),
        (0, 2, False, "AHEAD_TWO_STRIKES", "chase-away"),
        (3, 0, False, "BEHIND", "heart"),
        (3, 2, False, "FULL_COUNT", "lower-away"),
        (1, 2, True, "AHEAD_TWO_STRIKES", "lower-middle"),
    ]


    for balls, strikes, dp, exp_leverage, exp_zone in scenarios:
        leverage = strategy.get_leverage_state(balls, strikes)
        assert leverage == exp_leverage, f"Count {balls}-{strikes} should be {exp_leverage}, got {leverage}"

        choice = strategy.choose_pitch(balls, strikes, double_play_situation=dp)
        assert "selected_pitch" in choice
        assert "velocity_mph" in choice
        assert "spin_rpm" in choice
        assert choice["recommended_zone"] == exp_zone


def test_pitching_delivery_execution():
    """
    Consolidated Test 3: Pitch Delivery & Bivariate Gaussian Dispersion.
    Validates coordinate targeting, Gaussian dispersion math, radial miss calculation,
    and pitch effectiveness scoring.
    """
    mclean, judge = get_test_matchup()
    engine = PitchingEngine(pitcher=mclean, batter=judge)

    delivery = engine.execute_pitch(
        balls=1,
        strikes=2,
        outs=1,
        runners=(True, False, False),
        pitch_count=45,
        recent_pitches=["Four-Seam Fastball"],
        target_zone="chase-away",
    )

    assert "selected_pitch" in delivery
    assert "velocity_mph" in delivery
    assert "spin_rpm" in delivery
    assert "realized_x" in delivery and "realized_z" in delivery
    assert "radial_miss_in" in delivery
    assert "pitch_effectiveness" in delivery
    assert "adjusted_ratings" in delivery
    assert delivery["adjusted_ratings"]["pitch_count"] == 45
    assert "horizontal_break_in" in delivery
    assert "induced_vertical_break_in" in delivery
    assert "release_speed_mph" in delivery


def test_game_engine_pitch_integration():
    """
    Consolidated Test 4: GameEngine Simulation Hand-Off & Alias Integration.
    Validates end-to-end hand-off between GameEngine and PitchingEngine.
    """
    mclean, judge = get_test_matchup()
    away_team = {
        "name": "New York Yankees",
        "position_players": [judge],
        "pitchers": {"starters": [mclean], "bullpen": []},
    }
    home_team = {
        "name": "New York Mets",
        "position_players": [judge],
        "pitchers": {"starters": [mclean], "bullpen": []},
    }
    game = GameEngine(home_team, away_team, "Mets", "Yankees")

    # 1. Primary hand-off: game.pitch()
    pitch_res = game.pitch(target_zone="lower-away")
    assert pitch_res["status"] == "success"
    details = pitch_res["pitch_details"]
    assert details["adjusted_ratings"]["pitch_count"] == 1
    assert "gameday_packet" in details

    packet = details["gameday_packet"]
    assert packet["meta"]["pitcherHand"] in ("R", "L")
    assert set(packet["release"].keys()) == {"x", "y", "z"}
    assert "horizontalBreakInches" in packet["execution"]
    assert "inducedVerticalBreakInches" in packet["execution"]
    assert "releaseSpeedMph" in packet["execution"]

    # 2. Alias hand-off: game.pitching_engine()
    alias_res = game.pitching_engine(target_zone="heart")
    assert alias_res["status"] == "success"
    alias_details = alias_res["pitch_details"]
    assert alias_details["adjusted_ratings"]["pitch_count"] == 2


def test_current_pitcher_payload_uses_real_control():
    """The live state payload must expose the pitcher's real control rating."""
    mclean, judge = get_test_matchup()
    away_team = {
        "name": "New York Yankees",
        "position_players": [judge],
        "pitchers": {"starters": [mclean], "bullpen": []},
    }
    home_team = {
        "name": "New York Mets",
        "position_players": [judge],
        "pitchers": {"starters": [mclean], "bullpen": []},
    }
    game = GameEngine(home_team, away_team, "Mets", "Yankees")
    state = game.get_game_state_payload()
    expected_control = int(mclean.get_rating("control", 82))
    assert state["current_pitcher"]["control"] == expected_control
    assert state["current_pitcher"]["throws"] in ("R", "L")


def test_execute_pitch_uses_sampled_zone_target():
    """Auto-target pitches use a sampled point, never the nominal zone center."""
    mclean, judge = get_test_matchup()
    engine = PitchingEngine(mclean, judge)

    with patch(
        "backend.engine.pitching_engine.pitch_selection.intent.sample_zone_target",
        return_value=(0.123, 2.345, "SHADOW"),
    ) as sampler:
        delivery = engine.execute_pitch(
            balls=0, strikes=0, target_zone="upper-in"
        )

    sampler.assert_called_once()
    call_args, call_kwargs = sampler.call_args
    assert call_args == ("upper-in",)
    assert callable(call_kwargs.get("rng"))
    assert delivery["target_x"] == 0.123
    assert delivery["target_z"] == 2.345
    assert delivery["intended_zone_cat"] == "SHADOW"


def test_execute_pitch_custom_target_still_wins():
    """An exact glove aim bypasses zone sampling."""
    mclean, judge = get_test_matchup()
    engine = PitchingEngine(mclean, judge)

    with patch(
        "backend.engine.pitching_engine.pitch_selection.intent.sample_zone_target",
        return_value=(0.123, 2.345, "SHADOW"),
    ) as sampler:
        delivery = engine.execute_pitch(
            balls=0,
            strikes=0,
            custom_target={"x": 0.05, "z": 2.05},
        )

    sampler.assert_not_called()
    assert delivery["target_x"] == 0.05
    assert delivery["target_z"] == 2.05


def test_pitching_conftest_root_dir_points_to_repo_root(pitching_helpers):
    """tests/simulation/pitching/conftest.py ROOT_DIR must resolve to the repo root."""
    assert (pitching_helpers.ROOT_DIR / "backend").is_dir()


def run_all_tests():
    tests = [
        ("1. Pitcher In-Game Fatigue Ratings", test_pitcher_in_game_fatigue_ratings),
        ("2. Pitch Arsenal & Count Leverage Strategy", test_pitch_arsenal_and_strategy_leverage),
        ("3. Delivery Execution & Bivariate Gaussian Math", test_pitching_delivery_execution),
        ("4. GameEngine Simulation Hand-off & Alias", test_game_engine_pitch_integration),
        ("5. Live Payload Uses Real Control", test_current_pitcher_payload_uses_real_control),
        ("6. Sampled Zone Target", test_execute_pitch_uses_sampled_zone_target),
        ("7. Custom Target Override", test_execute_pitch_custom_target_still_wins),
    ]

    print("=" * 65)
    print("CONSOLIDATED TEST SUITE: Pitching Engine Subsystem")
    print("=" * 65)

    passed = 0
    for name, test_fn in tests:
        try:
            test_fn()
            print(f"[PASS] {name}")
            passed += 1
        except Exception as e:
            print(f"[FAIL] {name}: {e}")
            raise

    print("=" * 65)
    print(f"ALL {passed}/{len(tests)} CONSOLIDATED PITCHING TESTS PASSED!")
    print("=" * 65)


# --- Handedness & Arm-Side Bite ---
import random

from backend.database.db import get_player
from backend.engine.game_engine.geometry.gameday_math import sample_directional_dispersion
from backend.engine.models.player import Player
from tiers import TimingTier


def test_player_default_release_x_is_arm_side():
    righty = Player("Righty", throws="R", position="P")
    lefty = Player("Lefty", throws="L", position="P")

    assert righty.release_point_ft["x"] < 0
    assert lefty.release_point_ft["x"] > 0


def test_early_miss_is_arm_side_for_each_hand():
    rng = random.Random(20261102)
    for hand, expected_sign in (("R", -1), ("L", 1)):
        for _ in range(200):
            dx, dz, _ = sample_directional_dispersion(
                executed_radius_inches=4.0,
                timing_tier=TimingTier.OKAY,
                pitcher_hand=hand,
                timing_label="EARLY • OKAY",
                rng=rng,
            )
            assert dz > 0
            assert dx * expected_sign > 0


def test_seeded_pitchers_use_arm_side_release_points():
    for pitcher_id in (101, 401, 102):
        pitcher = get_player(pitcher_id)
        assert pitcher is not None
        assert pitcher.throws == "R"
        assert pitcher.release_point_ft["x"] < 0

    manaea = get_player(103)
    assert manaea is not None
    assert manaea.name == "Sean Manaea"
    assert manaea.throws == "L"
    assert manaea.release_point_ft["x"] > 0


def test_lhp_arsenal_keeps_rhp_normalized_break_signs():
    manaea = get_player(103)
    assert manaea is not None

    arsenal = {pitch["id"]: pitch for pitch in manaea.pitch_arsenal}
    assert arsenal["SWP"]["horizontal_break_in"] > 0
    assert arsenal["SL"]["horizontal_break_in"] > 0
    assert arsenal["CH"]["horizontal_break_in"] < 0
    assert arsenal["SI"]["horizontal_break_in"] < 0


def test_gameday_packet_release_matches_lhp_hand():
    from backend.engine.game_engine import GameEngine

    manaea = get_player(103)
    judge = get_player(201)
    assert manaea is not None and judge is not None

    home_roster = {
        "team_id": 1,
        "team_name": "New York Mets",
        "position_players": [judge],
        "pitchers": {"starters": [manaea], "bullpen": []},
    }
    away_roster = {
        "team_id": 2,
        "team_name": "New York Yankees",
        "position_players": [judge],
        "pitchers": {"starters": [manaea], "bullpen": []},
    }

    engine = GameEngine(
        home_roster,
        away_roster,
        "New York Mets",
        "New York Yankees",
        seed=42,
    )
    packet = engine.throw_pitch(selection_mode="user", pitch_name="Sweeper")

    assert packet["status"] == "success"
    gameday = packet["pitch_details"]["gameday_packet"]
    release = gameday["release"]
    assert release["x"] > 0
    assert gameday["meta"]["pitcherHand"] == "L"
    # Raw packet break stays RHP-normalized; the renderer mirrors it for LHP.
    assert gameday["execution"]["horizontalBreakInches"] > 0
    shape = gameday["execution"]["shape"]
    assert shape["verticalApproachAngleDeg"] < 0
    assert isinstance(shape["verticalOffsetInches"], float)


# --- Pitch Shape Separation ---
import random

from backend.engine.batting_engine.ai_swing import CpuSwingPlanner
from backend.engine.batting_engine.bat import Bat
from backend.engine.batting_engine.batters import InGameBatterRatings
from backend.engine.pitching_engine.pitch_execution.pitch_shape import (
    air_launch_parameters,
    build_pitch_shape,
    exit_velocity_adjustment,
    ground_ball_ev_adjustment,
    ground_ball_probability,
    ground_launch_parameters,
)
from backend.engine.pitching_engine.pitcher_info.pitch_effectiveness import (
    apply_effectiveness_to_exit_velocity,
)


def _ratings() -> InGameBatterRatings:
    return InGameBatterRatings(
        batter_id=1,
        batter_name='League Average',
        handedness='R',
        batter_side='R',
        power=60.0,
        contact=60.0,
        vision=60.0,
        speed=50.0,
        effective_contact=60.0,
        effective_discipline=60.0,
        hot_zones={},
    )


def _delivery(
    *,
    pitch_name: str,
    hb_in: float,
    ivb_in: float,
    realized_z: float = 2.5,
    velocity_mph: float = 94.0,
    effectiveness: float = 80.0,
    category: str = 'Fastball',
) -> dict:
    return {
        'selected_pitch': pitch_name,
        'pitch_category': category,
        'velocity_mph': velocity_mph,
        'spin_rpm': 2400,
        'horizontal_break_in': hb_in,
        'induced_vertical_break_in': ivb_in,
        'realized_x': 0.0,
        'realized_z': realized_z,
        'realized_zone_cat': 'SHADOW',
        'is_strike': True,
        'pitch_effectiveness': effectiveness,
        'release_point_ft': {'x': -1.85, 'y': 54.5, 'z': 5.9},
    }


def _whiff(delivery: dict) -> float:
    ratings = _ratings()
    planner = CpuSwingPlanner(ratings, Bat.from_ratings(ratings), rng=random.Random(1))
    return planner.compute_tier_probabilities(delivery, balls=0, strikes=0, approach_mode='AUTO')['WHIFF']


def _sample_shape_batted_ball(delivery: dict, rng: random.Random, ratings: InGameBatterRatings):
    shape = build_pitch_shape(delivery)
    velocity = float(delivery['velocity_mph'])
    eff = float(delivery['pitch_effectiveness'])
    base_ev = 84.5 + ratings.power * 0.145 + (velocity - 93.0) * 0.13 + exit_velocity_adjustment(shape)
    is_ground = rng.random() < ground_ball_probability(shape)
    base_ev += ground_ball_ev_adjustment(is_ground)
    ev = max(45.0, min(122.0, round(rng.gauss(base_ev, 6.8), 1)))
    ev = max(45.0, min(122.0, apply_effectiveness_to_exit_velocity(ev, eff)))
    mean_launch, launch_sigma = ground_launch_parameters() if is_ground else air_launch_parameters(shape)
    la = max(-10.0, min(78.0, round(rng.gauss(mean_launch, launch_sigma), 1)))
    return la, ev


def _samples(delivery: dict, n: int = 10000, seed: int = 20261103):
    rng = random.Random(seed)
    ratings = _ratings()
    launch = []
    ev = []
    for _ in range(n):
        la, exit_v = _sample_shape_batted_ball(delivery, rng, ratings)
        launch.append(la)
        ev.append(exit_v)
    return launch, ev


def _rates(delivery: dict, n: int = 10000, seed: int = 20261103):
    launch, ev = _samples(delivery, n=n, seed=seed)
    ground = sum(1 for value in launch if value < 8.0) / len(launch)
    popup = sum(1 for value in launch if value > 38.0) / len(launch)
    return {
        'ground': ground,
        'popup': popup,
        'mean_launch': sum(launch) / len(launch),
        'mean_ev': sum(ev) / len(ev),
    }


def test_same_location_shape_separation():
    four = _delivery(pitch_name='Four-Seam Fastball', hb_in=-7.0, ivb_in=16.0)
    sink = _delivery(pitch_name='Sinker', hb_in=-14.0, ivb_in=6.0)

    four_shape = build_pitch_shape(four)
    sink_shape = build_pitch_shape(sink)

    assert sink_shape.vaa_deg <= four_shape.vaa_deg - 1.0
    assert sink_shape.vertical_offset_in <= four_shape.vertical_offset_in - 5.0
    assert _whiff(four) >= _whiff(sink) + 0.02

    four_rates = _rates(four)
    sink_rates = _rates(sink)
    assert four_rates['mean_launch'] >= sink_rates['mean_launch'] + 4.5
    assert four_rates['mean_ev'] >= sink_rates['mean_ev'] + 1.5
    assert sink_rates['ground'] >= four_rates['ground'] + 0.10
    assert sink_rates['popup'] < four_rates['popup']


def _mix_delivery(pitch_name: str, hb_in: float, ivb_in: float, z_values: list) -> list:
    return [
        _delivery(
            pitch_name=pitch_name,
            hb_in=hb_in,
            ivb_in=ivb_in,
            realized_z=z,
        )
        for z in z_values
    ]


def _mix_rates(deliveries: list, n: int = 4000, seed: int = 20261103):
    rng = random.Random(seed)
    ratings = _ratings()
    planner = CpuSwingPlanner(ratings, Bat.from_ratings(ratings), rng=random.Random(seed))
    launch = []
    ev = []
    whiffs = []
    for index in range(n):
        delivery = deliveries[index % len(deliveries)]
        whiffs.append(
            planner.compute_tier_probabilities(
                delivery, balls=0, strikes=0, approach_mode='AUTO'
            )['WHIFF']
        )
        la, exit_v = _sample_shape_batted_ball(delivery, rng, ratings)
        launch.append(la)
        ev.append(exit_v)
    return {
        'whiff': sum(whiffs) / len(whiffs),
        'ground': sum(1 for value in launch if value < 8.0) / len(launch),
        'popup': sum(1 for value in launch if value > 38.0) / len(launch),
        'mean_launch': sum(launch) / len(launch),
        'mean_ev': sum(ev) / len(ev),
    }


def test_typical_location_mix_hits_baselines():
    four_mix = _mix_delivery(
        'Four-Seam Fastball',
        -7.0,
        16.0,
        [3.15] * 50 + [2.6] * 30 + [2.1] * 20,
    )
    sink_mix = _mix_delivery(
        'Sinker',
        -14.0,
        6.0,
        [1.85] * 60 + [2.4] * 30 + [2.9] * 10,
    )

    four = _mix_rates(four_mix)
    sink = _mix_rates(sink_mix)

    assert 0.25 <= four['whiff'] <= 0.31, four
    assert 0.15 <= sink['whiff'] <= 0.20, sink
    assert 0.32 <= four['ground'] <= 0.36, four
    assert 0.52 <= sink['ground'] <= 0.62, sink
    assert four['whiff'] >= sink['whiff'] + 0.04
    assert sink['ground'] >= four['ground'] + 0.20
    assert four['popup'] > sink['popup']


def test_elite_and_poor_pitchers_cross_the_baseline_bands():
    elite_four = _delivery(
        pitch_name='Four-Seam Fastball',
        hb_in=-5.0,
        ivb_in=19.0,
        realized_z=3.15,
        velocity_mph=98.0,
        effectiveness=92.0,
    )
    poor_four = _delivery(
        pitch_name='Four-Seam Fastball',
        hb_in=-8.0,
        ivb_in=13.0,
        realized_z=3.15,
        velocity_mph=90.0,
        effectiveness=65.0,
    )
    elite_sink = _delivery(
        pitch_name='Sinker',
        hb_in=-17.0,
        ivb_in=3.0,
        realized_z=1.85,
        velocity_mph=96.0,
        effectiveness=92.0,
    )
    poor_sink = _delivery(
        pitch_name='Sinker',
        hb_in=-12.0,
        ivb_in=9.0,
        realized_z=2.4,
        velocity_mph=88.0,
        effectiveness=65.0,
    )

    elite_four_whiff = _whiff(elite_four)
    poor_four_whiff = _whiff(poor_four)
    elite_sink_rates = _rates(elite_sink)
    poor_sink_rates = _rates(poor_sink)

    assert elite_four_whiff > 0.31
    assert poor_four_whiff < 0.25
    assert elite_sink_rates['ground'] > 0.62
    assert poor_sink_rates['ground'] < 0.52


def test_shape_is_deterministic():
    delivery = _delivery(pitch_name='Sinker', hb_in=-14.0, ivb_in=6.0)
    first = build_pitch_shape(delivery)
    second = build_pitch_shape(dict(delivery))
    assert first == second


def test_vaa_reflects_break_power_for_sweeper_and_knuckle_curve():
    import math

    sweeper = _delivery(
        pitch_name='Sweeper',
        hb_in=17.5,
        ivb_in=3.0,
        velocity_mph=82.5,
        category='Breaking',
    )
    sweeper_quad = build_pitch_shape(dict(sweeper, break_power=2.0))
    sweeper_auto = build_pitch_shape(sweeper)
    sweeper_late = build_pitch_shape(dict(sweeper, break_power=3.0))
    assert math.isclose(sweeper_auto.vaa_deg, sweeper_late.vaa_deg, abs_tol=1e-9)
    assert sweeper_late.vaa_deg > sweeper_quad.vaa_deg

    curve = _delivery(
        pitch_name='Knuckle Curve',
        hb_in=-8.0,
        ivb_in=-12.0,
        velocity_mph=82.0,
        category='Breaking',
    )
    curve_quad = build_pitch_shape(dict(curve, break_power=2.0))
    curve_late = build_pitch_shape(curve)
    assert curve_late.vaa_deg < curve_quad.vaa_deg
