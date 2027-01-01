#!/usr/bin/env python3
"""
Batting Engine Test Suite.

Covers batter rating/zone normalization, swing-decision behavior, contact
monotonicity, deterministic execution, GameEngine two-phase integration,
telemetry correctness, API ordering, and seeded outcome calibration.
"""

import random
from collections import Counter
from pathlib import Path
import sys

# Ensure repository root is on sys.path

from backend.api.app import create_app
from backend.database.db import get_player
from backend.engine.ai.batting import BatterStrategy, CpuSwingPlanner
from backend.engine.batting_engine import (
    Bat,
    BattingEngine,
    BatterActivity,
    BatterInstanceManager,
    DEFAULT_BATTER_ZONE_XWOBA,
    InGameBatterRatings,
    LEAGUE_AVG_XWOBA,
    SwingInput,
    normalize_zone_xwoba,
)
from backend.engine.game_engine import GameEngine
from backend.engine.models.player import Player


def _ratings(
    power=60.0,
    contact=60.0,
    vision=60.0,
    speed=60.0,
    hand='R',
    zones=None,
    pitcher_hand='R',
) -> InGameBatterRatings:
    batter = {
        'id': 1,
        'name': 'Test Batter',
        'handedness': hand,
        'ratings': {
            'power': power,
            'contact': contact,
            'vision': vision,
            'speed': speed,
        },
        'zones': zones or {},
        'zone_xwoba': zones or {},
    }
    return BatterInstanceManager.get_adjusted_ratings(
        batter, pitcher_hand=pitcher_hand
    )


def _delivery(
    category='SHADOW',
    is_strike=True,
    pitch_category='Fastball',
    velocity=93.0,
    effectiveness=50.0,
    x=0.0,
    z=2.5,
):
    return {
        'selected_pitch': '4-Seam Fastball',
        'pitch_category': pitch_category,
        'velocity_mph': velocity,
        'spin_rpm': 2400,
        'horizontal_break_in': 6.0,
        'induced_vertical_break_in': 10.0,
        'realized_x': x,
        'realized_z': z,
        'realized_zone_cat': category,
        'is_strike': is_strike,
        'pitch_effectiveness': effectiveness,
    }


def _game(seed=42, batter_id=4):
    pitcher = get_player(1)
    batter = get_player(batter_id)
    away = {
        'name': 'Away',
        'position_players': [batter],
        'pitchers': {'starters': [pitcher], 'bullpen': []},
    }
    home = {
        'name': 'Home',
        'position_players': [batter],
        'pitchers': {'starters': [pitcher], 'bullpen': []},
    }
    return GameEngine(home, away, 'Home', 'Away', seed=seed)


def test_normalize_zone_xwoba_uses_xwoba_and_neutral_defaults():
    neutral = normalize_zone_xwoba(None)
    assert neutral == DEFAULT_BATTER_ZONE_XWOBA
    assert neutral['heart'] == LEAGUE_AVG_XWOBA

    zones = normalize_zone_xwoba([{'name': 'heart', 'xwoba': 0.450}])
    assert abs(zones['heart'] - 0.450) < 1e-9
    assert zones['chase-away'] == DEFAULT_BATTER_ZONE_XWOBA['chase-away']

    direct = normalize_zone_xwoba({'heart': 0.555})
    assert direct['heart'] == 0.555


def test_batter_ratings_come_from_the_actual_player():
    stanton = get_player(4)  # legacy 4 maps to Giancarlo Stanton on 2026 rosters
    assert stanton.name == 'Giancarlo Stanton'
    ratings = BatterInstanceManager.get_adjusted_ratings(stanton, pitcher_hand='R')
    assert ratings.power == 99
    assert ratings.contact == 72
    assert ratings.vision == 74
    assert ratings.speed == 50
    assert ratings.zone_xwoba['heart'] == DEFAULT_BATTER_ZONE_XWOBA['heart']

    judge = get_player(2)
    judge_ratings = BatterInstanceManager.get_adjusted_ratings(judge, pitcher_hand='R')
    assert judge_ratings.power == 99
    assert set(judge_ratings.zone_xwoba) == set(DEFAULT_BATTER_ZONE_XWOBA)


def test_vision_and_count_change_swing_probability():
    chase = _delivery(category='CHASE', is_strike=False, x=1.2, z=2.5)

    low_vision = BatterStrategy(_ratings(vision=40), rng=random.Random(1))
    high_vision = BatterStrategy(_ratings(vision=95), rng=random.Random(1))

    low_prob = low_vision.decide_swing(
        chase, actual_zone_name='chase-away', balls=0, strikes=0
    )[1]
    high_prob = high_vision.decide_swing(
        chase, actual_zone_name='chase-away', balls=0, strikes=0
    )[1]
    assert high_prob < low_prob

    two_strike_prob = high_vision.decide_swing(
        chase, actual_zone_name='chase-away', balls=0, strikes=2
    )[1]
    assert two_strike_prob > high_prob

    green_light = high_vision.decide_swing(
        _delivery(category='HEART', is_strike=True),
        actual_zone_name='heart',
        balls=3,
        strikes=0,
    )[1]
    assert green_light <= 0.30


def test_whiff_and_exit_velocity_follow_ratings_and_pitch_quality():
    weak_ratings = _ratings(contact=40)
    strong_ratings = _ratings(contact=95)
    weak_planner = CpuSwingPlanner(weak_ratings, Bat.from_ratings(weak_ratings), rng=random.Random(3))
    strong_planner = CpuSwingPlanner(strong_ratings, Bat.from_ratings(strong_ratings), rng=random.Random(3))

    fastball = _delivery(
        category='SHADOW', is_strike=True, pitch_category='Fastball',
        velocity=95.0, effectiveness=45.0,
    )
    breaking = _delivery(
        category='SHADOW', is_strike=True, pitch_category='Breaking',
        velocity=84.0, effectiveness=75.0,
    )
    breaking['horizontal_break_in'] = 14.0
    breaking['induced_vertical_break_in'] = -8.0

    weak_whiff = weak_planner.compute_tier_probabilities(fastball)['WHIFF']
    strong_whiff = strong_planner.compute_tier_probabilities(fastball)['WHIFF']
    breaking_whiff = strong_planner.compute_tier_probabilities(breaking)['WHIFF']
    assert strong_whiff < weak_whiff
    assert breaking_whiff > strong_whiff

    def average_ev(power):
        ratings = _ratings(power=power)
        bat = Bat.from_ratings(ratings)
        planner = CpuSwingPlanner(ratings, bat, rng=random.Random(11))
        heart_fb = _delivery(category='HEART', is_strike=True, velocity=95.0, effectiveness=80.0)
        values = []
        for _ in range(150):
            swing = planner.plan_swing(heart_fb, actual_zone_name='heart')
            result = bat.resolve_swing(heart_fb, swing, actual_zone_name='heart')
            if (
                result.contacted
                and result.exit_velocity_mph is not None
                and abs(result.spray_angle_deg or 0.0) <= 45.0
            ):
                values.append(result.exit_velocity_mph)
        return sum(values) / len(values)

    assert average_ev(99) > average_ev(45) + 3.0


def test_batting_engine_is_deterministic_for_a_seed():
    batter = Player(
        name='Deterministic Batter',
        id=99,
        ratings={'power': 70, 'contact': 70, 'vision': 70, 'speed': 60},
        zones={'heart': 0.55},
    )
    delivery = _delivery(category='HEART', is_strike=True)
    kwargs = dict(
        balls=1,
        strikes=1,
        outs=0,
        runners=(False, False, False),
        situation='NEUTRAL',
        actual_zone_name='heart',
    )

    first = BattingEngine(batter, delivery, rng=random.Random(1234)).resolve(**kwargs)
    second = BattingEngine(batter, delivery, rng=random.Random(1234)).resolve(**kwargs)
    assert first.to_dict() == second.to_dict()
    assert first.call in {
        'BALL', 'CALLED_STRIKE', 'SWINGING_STRIKE', 'FOUL', 'IN_PLAY_OUT',
        'SINGLE', 'DOUBLE', 'TRIPLE', 'HOME_RUN',
    }


def test_game_engine_two_phase_applies_result_only_on_resolve():
    game = _game(seed=7)
    before = (game.balls, game.strikes, game.outs, dict(game.score))

    thrown = game.throw_pitch()
    assert thrown['status'] == 'success'
    assert thrown['phase'] == 'THROWN'
    assert (game.balls, game.strikes, game.outs, dict(game.score)) == before
    assert game.has_pending_pitch is True

    duplicate = game.throw_pitch()
    assert duplicate['status'] == 'error'

    resolved = game.resolve_pitch()
    assert resolved['status'] == 'success'
    assert resolved['phase'] == 'RESOLVED'
    assert game.has_pending_pitch is False
    assert resolved['pitch_details']['batter_decision'] in ('SWING', 'TAKE')


def test_seeded_game_engine_sequence_is_reproducible():
    first = _game(seed=2026)
    second = _game(seed=2026)

    for _ in range(12):
        thrown_a = first.throw_pitch()
        thrown_b = second.throw_pitch()
        assert thrown_a['pitch_details']['gameday_packet']['execution']['realizedX'] == (
            thrown_b['pitch_details']['gameday_packet']['execution']['realizedX']
        )
        assert thrown_a['pitch_details']['gameday_packet']['strategy']['selectedPitch'] == (
            thrown_b['pitch_details']['gameday_packet']['strategy']['selectedPitch']
        )

        resolved_a = first.resolve_pitch()
        resolved_b = second.resolve_pitch()
        assert resolved_a['pitch_details']['pitch_result'] == (
            resolved_b['pitch_details']['pitch_result']
        )
        assert resolved_a['pitch_details']['exit_velocity_mph'] == (
            resolved_b['pitch_details']['exit_velocity_mph']
        )


def test_game_state_reports_real_batter_telemetry_and_live_stats():
    batter_game = _game(seed=3, batter_id=4)
    payload = batter_game.get_game_state_payload()['current_batter']
    assert payload['name'] == 'Giancarlo Stanton'
    assert payload['handedness'] in ('R', 'L', 'S')
    assert payload['power'] == 99
    assert payload['contact'] == 72
    assert payload['vision'] == 74
    assert payload['zone_xwoba']['heart'] == DEFAULT_BATTER_ZONE_XWOBA['heart']
    assert 'hot_zones' not in payload
    assert payload['stats'] == {
        'at_bats': 0,
        'hits': 0,
        'rbis': 0,
        'home_runs': 0,
        'runs': 0,
        'grounded_into_double_play': 0,
    }

    judge_game = _game(seed=3, batter_id=2)
    judge_payload = judge_game.get_game_state_payload()['current_batter']
    assert judge_payload['power'] == 99
    assert set(judge_payload['zone_xwoba']) == set(DEFAULT_BATTER_ZONE_XWOBA)
    assert 'hot_zones' not in judge_payload
    assert 'DEAD_RED_PULL' in judge_payload['traits']

    batter_game.sim_at_bat()
    assert isinstance(
        batter_game.get_game_state_payload()['current_batter']['stats'], dict
    )


def test_game_engine_tracks_live_batting_line():
    game = _game(seed=5, batter_id=4)
    batter = get_player(4)
    activity = BatterActivity(
        decision='SWING',
        swing_probability=0.9,
        pitch_result='HOME_RUN',
        call='HOME_RUN',
        description='Home run',
        is_in_play=True,
        is_strike=False,
        zone_name='heart',
        zone_category='HEART',
        exit_velocity_mph=108.0,
        launch_angle_deg=27.0,
        spray_angle_deg=12.0,
        contact_quality='BARREL',
        batter_ratings={},
    )

    runs_before = game.score[game.away_name]
    game._apply_batter_activity(activity, batter)
    line = game._batter_game_stats[game._batter_stats_key(batter)]
    assert line == {
        'at_bats': 1,
        'hits': 1,
        'rbis': 1,
        'home_runs': 1,
        'runs': 1,
        'grounded_into_double_play': 0,
    }
    assert game.score[game.away_name] == runs_before + 1


def test_seeded_outcome_distribution_is_baseball_like():
    pitcher = get_player(1)
    batter = Player(
        name='Average Batter',
        id=999,
        ratings={'power': 60, 'contact': 60, 'vision': 60, 'speed': 60},
        zones={},
    )

    def make_game(seed):
        away = {
            'name': 'Away',
            'position_players': [batter],
            'pitchers': {'starters': [pitcher], 'bullpen': []},
        }
        home = {
            'name': 'Home',
            'position_players': [batter],
            'pitchers': {'starters': [pitcher], 'bullpen': []},
        }
        return GameEngine(home, away, 'Home', 'Away', seed=seed)

    results = []
    seed = 12345
    game = make_game(seed)
    while len(results) < 2000:
        if game.game_over:
            seed += 1
            game = make_game(seed)
        results.append(game.sim_at_bat()['pitch_details']['pitch_result'])

    counts = Counter(results)
    plate_appearances = len(results)
    strikeouts = counts['CALLED_STRIKE'] + counts['SWINGING_STRIKE']
    walks = counts['BALL']
    home_runs = counts['HOME_RUN']
    hits = counts['SINGLE'] + counts['DOUBLE'] + counts['TRIPLE']
    in_play_outs = (
        counts['IN_PLAY_OUT']
        + counts['DOUBLE_PLAY']
        + counts['FIELDERS_CHOICE']
        + counts['ERROR']
    )

    # Corrected arm-side dispersion and the pitch-shape contact model shift the
    # location/contact mix; ball-radius edge inclusion also adds borderline
    # strikes. Keep the broad baseball-like calibration band.
    assert 0.15 <= strikeouts / plate_appearances <= 0.27
    assert 0.06 <= walks / plate_appearances <= 0.16
    assert 0.01 <= home_runs / plate_appearances <= 0.06
    assert 0.26 <= hits / max(1, hits + in_play_outs) <= 0.38


def test_two_phase_api_ordering_and_conflicts():
    client = create_app().test_client()
    response = client.post('/api/start_game', json={'seed': 9})
    assert response.status_code == 200

    before = client.get('/api/state').get_json()['game_state']
    thrown = client.post('/api/pitch/throw', json={})
    assert thrown.status_code == 200
    thrown_data = thrown.get_json()
    assert thrown_data['phase'] == 'THROWN'
    after_throw = client.get('/api/state').get_json()['game_state']
    assert (after_throw['balls'], after_throw['strikes'], after_throw['outs']) == (
        before['balls'], before['strikes'], before['outs']
    )

    duplicate = client.post('/api/pitch/throw', json={})
    assert duplicate.status_code == 409

    resolved = client.post('/api/pitch/resolve', json={})
    assert resolved.status_code == 200
    assert resolved.get_json()['phase'] == 'RESOLVED'

    missing = client.post('/api/pitch/resolve', json={})
    assert missing.status_code == 409


def test_bat_ground_ball_produces_realistic_infield_out():
    batter = Player(
        name='Grounder Tester',
        id=98,
        ratings={'power': 70, 'contact': 80, 'vision': 75, 'speed': 70},
        zones={},
    )
    delivery = {
        'selected_pitch': 'Sinker',
        'pitch_category': 'Fastball',
        'velocity_mph': 92.0,
        'realized_x': 0.1,
        'realized_z': 1.8,
        'horizontal_break_in': 14.0,
        'induced_vertical_break_in': 4.0,
        'realized_zone_cat': 'HEART',
        'is_strike': True,
        'pitch_effectiveness': 85.0,
    }
    # Aim slightly above the ball center to drive it downward as a ground ball.
    swing = SwingInput(aim_x=0.1, aim_y=1.90, timing_offset_ms=0.0, charge=0.75)
    activity = BattingEngine(batter, delivery, rng=random.Random(42)).resolve(
        balls=0,
        strikes=0,
        outs=0,
        runners=(False, False, False),
        situation='NEUTRAL',
        actual_zone_name='heart',
        swing_input=swing,
    )
    assert activity.is_in_play is True
    assert activity.launch_angle_deg is not None and activity.launch_angle_deg < 10.0
    assert activity.batted_ball is not None
    assert activity.batted_ball['distance_ft'] >= 60.0
    assert activity.call in ('IN_PLAY_OUT', 'SINGLE')


def test_batting_engine_accepts_swing_input_dict_and_rejects_invalid():
    batter = Player(
        name='Interactive Tester',
        id=97,
        ratings={'power': 80, 'contact': 80, 'vision': 80, 'speed': 65},
        zones={},
    )
    delivery = _delivery(category='HEART', is_strike=True)
    kwargs = dict(
        balls=0,
        strikes=0,
        outs=0,
        runners=(False, False, False),
        situation='NEUTRAL',
        actual_zone_name='heart',
    )
    hit_act = BattingEngine(batter, delivery, rng=random.Random(1)).resolve(
        **kwargs,
        swing_input={'aim_x': 0.0, 'aim_y': 2.45, 'timing_offset_ms': 0.0, 'charge': 0.8},
    )
    assert hit_act.decision == 'SWING'
    assert hit_act.call != 'SWINGING_STRIKE'

    bad_act = BattingEngine(batter, delivery, rng=random.Random(1)).resolve(
        **kwargs,
        swing_input={'aim_x': float('nan'), 'aim_y': 2.5},
    )
    assert bad_act.decision == 'SWING'
    assert bad_act.call == 'SWINGING_STRIKE'


def test_batting_engine_explicit_swing_reaction_preserves_caller_rng_stream():
    from backend.engine.game_engine.orchestration.controllers import BatterReaction

    batter = Player(
        name='Explicit Swing Tester',
        id=96,
        ratings={'power': 75, 'contact': 75, 'vision': 75, 'speed': 65},
        zones={},
    )
    delivery = _delivery(category='HEART', is_strike=True)
    caller_rng = random.Random(2026)
    ref_rng = random.Random(2026)

    act = BattingEngine(batter, delivery, rng=caller_rng).resolve(
        balls=0,
        strikes=0,
        outs=0,
        runners=(False, False, False),
        situation='NEUTRAL',
        actual_zone_name='heart',
        reaction=BatterReaction.explicit('SWING'),
    )
    assert act.decision == 'SWING'
    assert caller_rng.random() == ref_rng.random()

