#!/usr/bin/env python3
"""
Pitch selection contract tests.

Covers AI vs. user selection, the tactical ``pitch_intent`` semantics, target
resolution precedence, practice forcing, and the API contract.
"""

from pathlib import Path
import random
import sys
from unittest.mock import patch

import pytest


from backend.api.app import create_app
from backend.database.db import get_player
from backend.engine.game_engine import GameEngine
from backend.engine.batting_engine.batter_info.batters import get_effective_batter_side
from backend.engine.game_engine.geometry.gameday_math import (
    CHASE_BORDER_FT,
    ZONE_X_MAX,
    ZONE_X_MIN,
    ZONE_Z_BOT,
    ZONE_Z_TOP,
    classify_gameday_zone,
    is_rulebook_strike,
)
from backend.engine.pitching_engine import PitchingEngine
from backend.engine.pitching_engine.pitch_selection import (
    PitchSelectionError,
    PitchSelectionMode,
    PitchStrategy,
    select_pitch,
)
from backend.engine.pitching_engine.pitch_selection.intent import pitch_specific_zone


def test_pitch_strategy_reuses_pre_extracted_arsenal():
    from backend.engine.models.player import Player
    from backend.engine.pitching_engine.pitcher_info.pitch_objects import PitchArsenal
    from backend.engine.pitching_engine.pitch_selection.strategy import PitchStrategy

    player = Player.from_dict({"id": 1, "name": "Pitcher", "pitch_arsenal": [{"name": "Cutter", "velocity_mph": 90}]})
    batter = Player.from_dict({"id": 2, "name": "Batter"})
    arsenal = PitchArsenal.extract_from_pitcher(player)

    strategy = PitchStrategy(player, batter, arsenal=arsenal)
    assert strategy.arsenal_obj is arsenal
    assert strategy.pitch_arsenal[0]["name"] == "Cutter"


def _matchup():
    """Fixture: Nolan McLean (pitcher) and Aaron Judge (batter)."""
    p1 = get_player(1)
    p2 = get_player(2)
    pitcher = p1 if p1 and p1.is_pitcher else p2
    batter = p2 if p1 and p1.is_pitcher else p1
    assert pitcher is not None
    assert batter is not None
    return pitcher, batter


def _engine(seed: int = 7) -> PitchingEngine:
    pitcher, batter = _matchup()
    return PitchingEngine(pitcher, batter, rng=random.Random(seed))


def _select(engine: PitchingEngine, **kwargs):
    kwargs.setdefault('balls', 0)
    kwargs.setdefault('strikes', 0)
    kwargs.setdefault('rng', engine.rng)
    return select_pitch(engine.strategy, engine.arsenal, **kwargs)


def test_ai_selection_returns_an_arsenal_pitch():
    engine = _engine()
    selection = _select(engine, selection_mode='ai')

    arsenal_names = {pitch.name for pitch in engine.arsenal.pitches}
    assert selection.mode is PitchSelectionMode.AI
    assert selection.source == 'AI'
    assert selection.pitch_name in arsenal_names
    assert selection.pitch is not None
    assert selection.pitch.name == selection.pitch_name


def test_user_selection_returns_the_requested_pitch():
    engine = _engine()
    selection = _select(
        engine,
        selection_mode='user',
        pitch_name='Spin Monster Sweeper',
    )

    assert selection.mode is PitchSelectionMode.USER
    assert selection.source == 'USER'
    assert selection.pitch_name == 'Spin Monster Sweeper'
    assert selection.pitch is not None
    assert selection.velocity_mph == float(selection.pitch.velocity_mph)
    assert selection.spin_rpm == int(selection.pitch.spin_rpm)


def test_user_selection_is_case_insensitive_and_rejects_unknown_names():
    engine = _engine()

    lowered = _select(
        engine,
        selection_mode='user',
        pitch_name='spin monster sweeper',
    )
    assert lowered.pitch_name == 'Spin Monster Sweeper'

    with pytest.raises(PitchSelectionError):
        _select(engine, selection_mode='user', pitch_name='Not A Real Pitch')


def test_four_seam_spellings_resolve_to_the_arsenal_pitch():
    engine = _engine()
    selection = _select(
        engine,
        selection_mode='user',
        pitch_name='4-Seam Fastball',
    )
    assert selection.pitch_name == 'Four-Seam Fastball'
    assert selection.pitch is not None


def test_state_payload_exposes_the_real_pitcher_arsenal():
    pitcher, batter = _matchup()
    game = GameEngine(
        {'name': 'New York Mets', 'position_players': [batter], 'pitchers': {'starters': [pitcher], 'bullpen': []}},
        {'name': 'New York Yankees', 'position_players': [batter], 'pitchers': {'starters': [pitcher], 'bullpen': []}},
        'Mets',
        'Yankees',
    )

    payload = game.get_game_state_payload()
    expected_names = [item['name'] for item in pitcher.pitch_arsenal]
    assert [item['name'] for item in payload['current_pitcher']['arsenal']] == expected_names
    assert payload['current_pitcher']['arsenal'][0]['velocity_mph'] == pytest.approx(
        pitcher.pitch_arsenal[0]['velocity_mph']
    )


def test_user_selection_requires_a_pitch_name():
    engine = _engine()
    with pytest.raises(PitchSelectionError):
        _select(engine, selection_mode='user')

    with pytest.raises(PitchSelectionError):
        _select(engine, selection_mode='user', pitch_name='')


def test_pitch_name_is_inferred_for_legacy_callers():
    engine = _engine()
    selection = _select(engine, pitch_name='Power Sinker')
    assert selection.mode is PitchSelectionMode.USER
    assert selection.pitch_name == 'Power Sinker'


def test_ai_mode_rejects_a_pitch_field():
    engine = _engine()
    with pytest.raises(PitchSelectionError):
        _select(engine, selection_mode='ai', pitch_name='Power Sinker')


def test_pitch_intent_never_changes_the_selected_pitch():
    engine = _engine()
    names = set()
    for intent in (None, 'STRIKE', 'CHASE', 'WASTE'):
        selection = _select(
            engine,
            selection_mode='user',
            pitch_name='Spike Curveball',
            pitch_intent=intent,
        )
        names.add(selection.pitch_name)
    assert names == {'Spike Curveball'}


def test_strike_intent_suppresses_the_ball_intent_mix():
    engine = _engine()
    sz_bot, sz_top = engine.batter.get_strike_zone_bounds()
    with patch(
        'backend.engine.pitching_engine.pitch_selection.intent.mix_ball_intent'
    ) as mixer:
        selection = _select(engine, pitch_intent='STRIKE')

    mixer.assert_not_called()
    target = selection.target_intent
    assert target.nominal_zone == 'lower-away'
    assert is_rulebook_strike(target.target_x, target.target_z, sz_bot, sz_top)


def test_strike_intent_falls_back_to_heart_for_chase_recommendations():
    engine = _engine()
    sz_bot, sz_top = engine.batter.get_strike_zone_bounds()
    # Two strikes recommends chase-away; STRIKE must fall back into the zone.
    selection = _select(engine, balls=0, strikes=2, pitch_intent='STRIKE')
    target = selection.target_intent
    assert target.nominal_zone == 'heart'
    assert is_rulebook_strike(target.target_x, target.target_z, sz_bot, sz_top)


def test_chase_intent_forces_a_chase_target():
    for seed in range(10):
        engine = _engine(seed=seed)
        sz_bot, sz_top = engine.batter.get_strike_zone_bounds()
        selection = _select(engine, pitch_intent='CHASE')
        target = selection.target_intent
        assert target.nominal_zone in ('chase-low', 'chase-away')
        assert target.intended_zone_cat == 'CHASE'
        assert not is_rulebook_strike(target.target_x, target.target_z, sz_bot, sz_top)


def test_waste_intent_forces_a_target_beyond_the_chase_band():
    for seed in range(10):
        engine = _engine(seed=seed)
        sz_bot, sz_top = engine.batter.get_strike_zone_bounds()
        selection = _select(engine, pitch_intent='WASTE')
        target = selection.target_intent
        assert target.intended_zone_cat == 'WASTE'
        assert classify_gameday_zone(target.target_x, target.target_z, sz_bot, sz_top) == 'WASTE'
        outside_chase = (
            target.target_x < ZONE_X_MIN - CHASE_BORDER_FT
            or target.target_x > ZONE_X_MAX + CHASE_BORDER_FT
            or target.target_z < sz_bot - CHASE_BORDER_FT
            or target.target_z > sz_top + CHASE_BORDER_FT
        )
        assert outside_chase


def test_omitted_intent_preserves_the_ball_intent_mix():
    engine = _engine()
    with patch(
        'backend.engine.pitching_engine.pitch_selection.intent.mix_ball_intent',
        return_value='chase-low',
    ) as mixer:
        selection = _select(engine)

    mixer.assert_called_once()
    assert selection.target_intent.nominal_zone == 'chase-low'


def test_invalid_pitch_intent_is_rejected():
    engine = _engine()
    with pytest.raises(PitchSelectionError):
        _select(engine, pitch_intent='FASTBALL')


def test_pitch_specific_target_bias_maps_four_seam_and_sinker():
    assert pitch_specific_zone('lower-away', '4-Seam Fastball', 'R', 'R') == 'upper-away'
    assert pitch_specific_zone('upper-middle', '4-Seam Fastball', 'R', 'R') == 'upper-middle'
    assert pitch_specific_zone('heart', 'Power Sinker', 'R', 'R') == 'lower-middle'
    assert pitch_specific_zone('middle-in', 'Power Sinker', 'R', 'R') == 'lower-in'
    assert pitch_specific_zone('middle-in', 'Power Sinker', 'L', 'R') == 'lower-away'
    assert pitch_specific_zone('chase-low', 'Power Sinker', 'R', 'R') == 'chase-low'


def test_user_pitch_specific_target_bias_applies_without_an_explicit_intent():
    engine = _engine()
    with patch(
        'backend.engine.pitching_engine.pitch_selection.intent.mix_ball_intent',
        side_effect=lambda recommended_zone, *args, **kwargs: recommended_zone,
    ):
        four = _select(
            engine,
            selection_mode='user',
            pitch_name='4-Seam Fastball',
        )
        sinker = _select(
            engine,
            selection_mode='user',
            pitch_name='Power Sinker',
        )

    assert four.target_intent.nominal_zone == 'upper-away'
    assert sinker.target_intent.nominal_zone == 'lower-away'


def test_explicit_intent_or_target_is_not_overridden_by_pitch_shape():
    engine = _engine()
    explicit_intent = _select(
        engine,
        selection_mode='user',
        pitch_name='4-Seam Fastball',
        pitch_intent='STRIKE',
    )
    explicit_target = _select(
        engine,
        selection_mode='user',
        pitch_name='4-Seam Fastball',
        target_zone='heart',
    )

    assert explicit_intent.target_intent.nominal_zone == 'lower-away'
    assert explicit_target.target_intent.nominal_zone == 'heart'


def test_execute_pitch_uses_the_user_pitch_in_delivery_telemetry():
    engine = _engine()
    pitch = engine.arsenal.get('Power Sinker')
    assert pitch is not None

    delivery = engine.execute_pitch(
        balls=0,
        strikes=0,
        selection_mode='user',
        pitch_name='Power Sinker',
        target_zone='heart',
    )

    assert delivery['selected_pitch'] == 'Power Sinker'
    assert delivery['velocity_mph'] == round(pitch.velocity_mph, 1)
    assert delivery['horizontal_break_in'] == pitch.horizontal_break_in
    assert delivery['induced_vertical_break_in'] == pitch.induced_vertical_break_in


def test_practice_delivery_builder_forces_the_pitch_and_exact_target():
    from backend.engine.game_modes.practice_mode import PracticeDeliveryBuilder
    engine = _engine()
    delivery = PracticeDeliveryBuilder.build(
        pitcher=engine.pitcher,
        arsenal=engine.arsenal,
        pitch_name='Spin Monster Sweeper',
        custom_target={'x': 0.0, 'z': 2.5},
    )

    assert delivery['selected_pitch'] == 'Spin Monster Sweeper'
    assert delivery['target_x'] == 0.0
    assert delivery['target_z'] == 2.5
    assert delivery['realized_x'] == 0.0
    assert delivery['realized_z'] == 2.5
    assert delivery['sigma'] == 0.0
    assert delivery['strat_result']['strategy_name'] == 'PRACTICE_DRILL'
    assert delivery['strat_result']['dynamic_modifier'] == 1.0


def test_recommendation_payload_still_matches_the_documented_shape():
    pitcher, batter = _matchup()
    game = GameEngine(
        {'name': 'New York Mets', 'position_players': [batter], 'pitchers': {'starters': [pitcher], 'bullpen': []}},
        {'name': 'New York Yankees', 'position_players': [batter], 'pitchers': {'starters': [pitcher], 'bullpen': []}},
        'Mets',
        'Yankees',
    )

    payload = game.calculate_strategy_and_intent()
    assert set(payload) == {
        'strategy_name',
        'situation_tag',
        'count_context',
        'rationale',
        'recommended_pitch',
        'recommended_zone',
        'pitch_weights',
        'zone_weights',
        'command_quality',
        'team_adjustments',
    }
    assert payload['pitch_weights']
    assert payload['zone_weights']
    assert payload['recommended_pitch']


@pytest.fixture()
def client():
    client = create_app().test_client()
    assert client.post('/api/start_game', json={'seed': 2027}).status_code == 200
    return client


def _throw(client, payload):
    response = client.post('/api/pitch/throw', json=payload)
    if response.status_code == 200:
        assert client.post(
            '/api/pitch/resolve', json={'batter_decision': 'TAKE'}
        ).status_code == 200
    return response


def test_api_accepts_ai_and_user_requests(client):
    ai = _throw(client, {'selection_mode': 'ai'})
    assert ai.status_code == 200
    assert ai.get_json()['pitch_details']['pitch_name']

    user = _throw(
        client,
        {
            'selection_mode': 'user',
            'pitch_name': 'Spin Monster Sweeper',
            'target_zone': 'heart',
        },
    )
    assert user.status_code == 200
    assert user.get_json()['pitch_details']['pitch_name'] == 'Spin Monster Sweeper'

    legacy = _throw(client, {'pitch_type': 'Power Sinker', 'target_zone': 'heart'})
    assert legacy.status_code == 200
    assert legacy.get_json()['pitch_details']['pitch_name'] == 'Power Sinker'

    legacy_seam = _throw(
        client, {'pitch_name': '4-Seam Fastball', 'target_zone': 'heart'}
    )
    assert legacy_seam.status_code == 200
    assert legacy_seam.get_json()['pitch_details']['pitch_name'] == 'Four-Seam Fastball'


def test_api_rejects_ambiguous_or_invalid_selection_contracts(client):
    missing_name = _throw(client, {'selection_mode': 'user'})
    assert missing_name.status_code == 400

    unknown_name = _throw(
        client, {'selection_mode': 'user', 'pitch_name': 'Not A Real Pitch'}
    )
    assert unknown_name.status_code == 400

    ai_with_pitch = _throw(
        client, {'selection_mode': 'ai', 'pitch_name': 'Power Sinker'}
    )
    assert ai_with_pitch.status_code == 400

    invalid_intent = _throw(client, {'pitch_intent': 'FASTBALL'})
    assert invalid_intent.status_code == 400


def test_practice_api_forces_the_requested_pitch_and_exact_target(client):
    assert client.post('/api/practice/start', json={}).status_code == 200

    thrown = client.post(
        '/api/practice/pitch/throw',
        json={
            'pitch_name': 'Spin Monster Sweeper',
            'target_x': 0.1,
            'target_z': 2.4,
        },
    )
    assert thrown.status_code == 200
    details = thrown.get_json()['pitch_details']
    assert details['pitch_name'] == 'Spin Monster Sweeper'
    packet = details['gameday_packet']
    assert packet['intent']['targetX'] == 0.1
    assert packet['intent']['targetZ'] == 2.4
    assert packet['execution']['realizedX'] == 0.1
    assert packet['execution']['realizedZ'] == 2.4


# --- Platoon Matchup ---
import pytest
from backend.database.db import get_player
from backend.engine.pitching_engine.pitcher_info.pitch_objects import PitchArsenal
from backend.engine.pitching_engine.pitch_selection.matchup import (
    BatterMatchupPlan,
    evaluate_platoon_and_arsenal,
)


def test_evaluate_platoon_same_handed():
    p1 = get_player(1)  # Nolan McLean (RHP)
    p2 = get_player(2)  # Aaron Judge (RHB)
    arsenal = PitchArsenal.extract_from_pitcher(p1)
    plan = evaluate_platoon_and_arsenal(p1, p2, arsenal)

    assert isinstance(plan, BatterMatchupPlan)
    assert plan.pitcher_hand == 'R'
    assert plan.batter_side == 'R'
    assert plan.platoon_advantage == 'PITCHER'
    assert 'Spin Monster Sweeper' in plan.pitch_base_weights
    # Breaking ball running away from same-hand batter receives platoon boost
    assert plan.pitch_base_weights['Spin Monster Sweeper'] > 0
    assert plan.primary_weapon is not None
    assert plan.recommended_attack_zone is not None


def test_evaluate_platoon_switch_hitter():
    p1 = get_player(1)  # RHP
    switch_batter = {
        'name': 'Switch Batter',
        'id': 99,
        'vitals': {'bats': 'S'},
        'hot_zones': {'heart': 0.6},
    }
    plan = evaluate_platoon_and_arsenal(p1, switch_batter)
    assert plan.batter_side == 'L'
    assert plan.platoon_advantage == 'BATTER'


def test_evaluate_platoon_opposite_handed_offspeed_boost():
    p1 = get_player(1)  # RHP
    lhb = {
        'name': 'Lefty Batter',
        'id': 100,
        'vitals': {'bats': 'L', 'handedness': 'L'},
    }
    arsenal_data = [
        {'name': '4-Seam Fastball', 'category': 'FASTBALL', 'usage_pct': 0.40},
        {'name': 'Changeup', 'category': 'OFFSPEED', 'usage_pct': 0.20},
        {'name': 'Sweeper', 'category': 'BREAKING', 'usage_pct': 0.30},
    ]
    pitcher = {
        'name': 'Test Pitcher',
        'id': 50,
        'vitals': {'throws': 'R'},
        'pitch_arsenal': arsenal_data,
    }
    plan = evaluate_platoon_and_arsenal(pitcher, lhb)
    assert plan.platoon_advantage == 'BATTER'
    # Changeup should receive opposite-hand boost, Sweeper should be discounted vs opposite hand
    assert plan.pitch_base_weights['Changeup'] > 0.20
    assert plan.pitch_base_weights['Sweeper'] < 0.30


# --- Unified Pitch Strategy ---
import pytest
from backend.database.db import get_player
from backend.engine.pitching_engine.pitch_selection.strategy import (
    PitchStrategy,
    calculate_strategy_and_intent,
)
from backend.engine.pitching_engine.pitcher_info import ActivePitcherState


def test_pitch_strategy_evaluate_matchup_returns_plan():
    pitcher = get_player(1)
    batter = get_player(2)
    strategy = PitchStrategy(pitcher, batter)

    plan = strategy.evaluate_matchup()
    assert plan is not None
    assert plan.pitcher_hand == 'R'
    assert plan.batter_side == 'R'
    assert strategy.matchup_plan is plan


def test_pitch_strategy_build_plan_unified_payload():
    pitcher = get_player(1)
    batter = get_player(2)
    strategy = PitchStrategy(pitcher, batter)

    res = strategy.build_plan(balls=0, strikes=2)
    expected_keys = {
        'strategy_name',
        'situation_tag',
        'count_context',
        'rationale',
        'recommended_pitch',
        'recommended_zone',
        'pitch_weights',
        'zone_weights',
        'command_quality',
        'repertoire_probabilities',
        'dynamic_modifier',
    }
    assert expected_keys.issubset(set(res.keys()))
    # Recommended pitch must be the #1 ranked pitch CPU would choose
    assert res['recommended_pitch'] == res['pitch_weights'][0]['pitch_name']
    assert res['recommended_zone']
    assert len(res['pitch_weights']) > 0
    assert len(res['zone_weights']) == 13


def test_calculate_strategy_and_intent_helper_in_strategy():
    pitcher = get_player(1)
    batter = get_player(2)
    payload = calculate_strategy_and_intent(
        outs=1,
        balls=3,
        strikes=2,
        bases={'first': 1, 'second': None, 'third': None},
        batter=batter,
        pitcher=pitcher,
    )
    assert payload['strategy_name']
    assert payload['recommended_pitch']
    assert payload['recommended_zone']
    assert len(payload['pitch_weights']) > 0
    assert len(payload['zone_weights']) == 13


def test_pitch_strategy_cross_at_bat_decay():
    pitcher = get_player(1)
    batter = get_player(2)
    state = ActivePitcherState.from_player(pitcher)
    # Throw 3 sweepers in earlier at-bats to this batter
    for _ in range(3):
        state.record_at_bat_pitch(batter, 'Spin Monster Sweeper')

    strategy = PitchStrategy(pitcher, batter, active_state=state)
    res = strategy.build_plan(balls=0, strikes=0)
    assert res['dynamic_modifier'] <= 1.0


# --- Repetition & Alternation ---
import pytest
from backend.engine.pitching_engine.pitch_selection.intent import pitch_specific_zone


def test_pitch_specific_zone_backward_compatibility():
    """Existing call signatures with no last pitch arguments remain 100% backward compatible."""
    assert pitch_specific_zone('lower-away', '4-Seam Fastball', 'R', 'R') == 'upper-away'
    assert pitch_specific_zone('upper-middle', '4-Seam Fastball', 'R', 'R') == 'upper-middle'
    assert pitch_specific_zone('heart', 'Power Sinker', 'R', 'R') == 'lower-middle'
    assert pitch_specific_zone('middle-in', 'Power Sinker', 'R', 'R') == 'lower-in'
    assert pitch_specific_zone('lower-away', 'Slider', 'R', 'R') == 'lower-away'


def test_fastball_alternation_when_doubling_up():
    """Doubling up on a fastball toggles horizontal edge corridors."""
    # Base mapping for 4SFB on lower-away is upper-away.
    # If the prior pitch was also 4SFB targeted at upper-away, alternate to upper-in!
    alt_zone = pitch_specific_zone(
        'lower-away',
        '4-Seam Fastball',
        pitcher_hand='R',
        batter_side='R',
        last_pitch_name='4-Seam Fastball',
        last_target_zone='upper-away',
    )
    assert alt_zone == 'upper-in'

    # If prior pitch targeted upper-in, alternate to upper-away
    alt_zone_2 = pitch_specific_zone(
        'lower-away',
        '4-Seam Fastball',
        pitcher_hand='R',
        batter_side='R',
        last_pitch_name='4-Seam Fastball',
        last_target_zone='upper-in',
    )
    assert alt_zone_2 == 'upper-away'


def test_sinker_alternation_when_doubling_up():
    """Doubling up on a sinker toggles arm-side and glove-side lower corners."""
    alt_zone = pitch_specific_zone(
        'lower-away',
        'Power Sinker',
        pitcher_hand='R',
        batter_side='R',
        last_pitch_name='Power Sinker',
        last_target_zone='lower-away',
    )
    assert alt_zone == 'lower-in'

    alt_zone_2 = pitch_specific_zone(
        'lower-away',
        'Power Sinker',
        pitcher_hand='R',
        batter_side='R',
        last_pitch_name='Power Sinker',
        last_target_zone='lower-in',
    )
    assert alt_zone_2 == 'lower-away'


def test_breaking_ball_alternation_when_doubling_up():
    """Doubling up on a breaking ball alternates in-zone locations or chase depths."""
    # When prior pitch was in-zone (lower-away), alternate to lower-in for RHP
    alt_zone = pitch_specific_zone(
        'lower-away',
        'Slider',
        pitcher_hand='R',
        batter_side='R',
        last_pitch_name='Slider',
        last_target_zone='lower-away',
    )
    assert alt_zone == 'lower-in'

    # When prior pitch was chase-away, alternate to chase-low
    alt_zone_chase = pitch_specific_zone(
        'chase-away',
        'Slider',
        pitcher_hand='R',
        batter_side='R',
        last_pitch_name='Slider',
        last_target_zone='chase-away',
    )
    assert alt_zone_chase == 'chase-low'


def test_offspeed_alternation_when_doubling_up():
    """Doubling up on offspeed alternates in-zone bottom zones."""
    alt_zone = pitch_specific_zone(
        'lower-away',
        'Changeup',
        pitcher_hand='R',
        batter_side='R',
        last_pitch_name='Changeup',
        last_target_zone='lower-away',
    )
    assert alt_zone == 'lower-middle'


def test_no_alternation_when_pitch_different():
    """When switching pitches (not doubling up), base pitch specific zone is preserved."""
    zone = pitch_specific_zone(
        'lower-away',
        'Slider',
        pitcher_hand='R',
        batter_side='R',
        last_pitch_name='4-Seam Fastball',
        last_target_zone='upper-away',
    )
    assert zone == 'lower-away'


def test_pitch_strategy_progressive_repetition_decay():
    """Verify progressive decay: 1 consecutive prior throw = 0.75x, 2 consecutive = 0.20x, 3+ = 0.02x."""
    from backend.database.db import get_player
    from backend.engine.pitching_engine.pitch_selection.strategy import PitchStrategy

    pitcher = get_player(1)
    batter = get_player(2)
    strategy = PitchStrategy(pitcher, batter)

    # 0 prior throws
    plan_0 = strategy.build_plan(balls=0, strikes=0, recent_pitches=[])
    prob_0 = plan_0['repertoire_probabilities']['Four-Seam Fastball']

    # 1 prior throw
    plan_1 = strategy.build_plan(balls=0, strikes=0, recent_pitches=['Four-Seam Fastball'])
    prob_1 = plan_1['repertoire_probabilities']['Four-Seam Fastball']
    assert prob_1 < prob_0

    # 2 consecutive prior throws (tripling up should be heavily suppressed)
    plan_2 = strategy.build_plan(balls=0, strikes=0, recent_pitches=['Four-Seam Fastball', 'Four-Seam Fastball'])
    prob_2 = plan_2['repertoire_probabilities']['Four-Seam Fastball']
    assert prob_2 < prob_1 * 0.5  # Distinctly lower than 1 prior throw!

    # 3 consecutive prior throws (quadrupling up should be practically eliminated)
    plan_3 = strategy.build_plan(balls=0, strikes=0, recent_pitches=['Four-Seam Fastball', 'Four-Seam Fastball', 'Four-Seam Fastball'])
    prob_3 = plan_3['repertoire_probabilities']['Four-Seam Fastball']
    assert prob_3 <= 0.05


def test_select_pitch_wires_pitch_sequence_and_alternates_location():
    from backend.database.db import get_player
    from backend.engine.pitching_engine.pitch_selection.selection import select_pitch
    from backend.engine.pitching_engine.pitcher_info.pitch_objects import PitchArsenal
    from backend.engine.pitching_engine.pitch_selection.strategy import PitchStrategy

    pitcher = get_player(1)  # Nolan McLean
    batter = get_player(2)   # Aaron Judge
    arsenal = PitchArsenal.extract_from_pitcher(pitcher)
    strategy = PitchStrategy(pitcher, batter)

    # In user selection mode with Four-Seam Fastball and no explicit target/intent,
    # doubling up on upper-away should automatically alternate to upper-in
    selection = select_pitch(
        strategy=strategy,
        arsenal=arsenal,
        balls=0,
        strikes=0,
        selection_mode='user',
        pitch_name='Four-Seam Fastball',
        pitch_sequence=[{
            'pitch_name': 'Four-Seam Fastball',
            'target_zone': 'upper-away',
            'zone_name': 'upper-away',
        }],
        rng=lambda: 0.99,
    )

    assert selection.recommended_zone == 'upper-in'
    assert selection.target_intent.nominal_zone == 'upper-in'


def test_game_engine_location_alternation_on_consecutive_same_pitches():
    """Verify that GameEngine passes pitch_sequence through and alternates target zones when repeating a pitch."""
    from backend.database.db import get_player
    from backend.engine.game_engine.main import GameEngine

    pitcher = get_player(1)
    batter = get_player(2)
    home = {'name': 'Home', 'position_players': [batter], 'pitchers': {'starters': [pitcher], 'bullpen': []}}
    away = {'name': 'Away', 'position_players': [batter], 'pitchers': {'starters': [pitcher], 'bullpen': []}}

    game = GameEngine(home, away, 'Home', 'Away', seed=10)

    # Throw a pitch with Four-Seam Fastball (user selection without explicit target)
    res1 = game.pitch(selection_mode='user', pitch_name='Four-Seam Fastball')
    zone1 = res1['pitch_details']['intended_zone']

    # Throw another pitch with Four-Seam Fastball in the same at-bat
    res2 = game.pitch(selection_mode='user', pitch_name='Four-Seam Fastball')
    zone2 = res2['pitch_details']['intended_zone']

    # Because res1 targeted Four-Seam Fastball at zone1, res2 must alternate and not equal zone1
    assert zone2 != zone1


def test_calculate_strategy_and_intent_adapts_with_pitch_sequence():
    """Verify calculate_strategy_and_intent receives pitch_sequence and decays repeated pitches."""
    from backend.database.db import get_player
    from backend.engine.pitching_engine.pitch_selection.strategy import calculate_strategy_and_intent

    pitcher = get_player(1)  # Nolan McLean
    batter = get_player(2)   # Aaron Judge

    # Pitch 1 (empty sequence) on 2-2 count recommends putaway Sweeper
    rec_0 = calculate_strategy_and_intent(
        outs=0,
        balls=2,
        strikes=2,
        bases={},
        batter=batter,
        pitcher=pitcher,
        pitch_sequence=[],
    )
    assert rec_0['recommended_pitch'] == 'Spin Monster Sweeper'

    # Pitch 2 (after 1 Sweeper thrown) should immediately pivot away to another pitch
    rec_1 = calculate_strategy_and_intent(
        outs=0,
        balls=2,
        strikes=2,
        bases={},
        batter=batter,
        pitcher=pitcher,
        pitch_sequence=[{
            'pitch_name': 'Spin Monster Sweeper',
            'target_zone': 'chase-away',
        }],
    )
    assert rec_1['recommended_pitch'] != 'Spin Monster Sweeper'
    assert rec_1['recommended_pitch'] == 'Spike Curveball'

    # Pitch 3 (after 2 consecutive Sweepers)
    rec_2 = calculate_strategy_and_intent(
        outs=0,
        balls=2,
        strikes=2,
        bases={},
        batter=batter,
        pitcher=pitcher,
        pitch_sequence=[
            {'pitch_name': 'Spin Monster Sweeper', 'target_zone': 'chase-away'},
            {'pitch_name': 'Spin Monster Sweeper', 'target_zone': 'chase-low'},
        ],
    )
    sweeper_w = next(p['probability_pct'] for p in rec_2['pitch_weights'] if p['pitch_name'] == 'Spin Monster Sweeper')
    assert sweeper_w < 15.0
    assert rec_2['recommended_pitch'] != 'Spin Monster Sweeper'


def test_two_two_count_tactical_setup():
    """Verify 2-2 count is treated as TWO_TWO_BATTLE with shadow zone targeting and live fastballs."""
    from backend.database.db import get_player
    from backend.engine.pitching_engine.pitch_selection.strategy import PitchStrategy

    pitcher = get_player(1)  # Nolan McLean
    batter = get_player(2)   # Aaron Judge
    strat = PitchStrategy(pitcher, batter)

    assert strat.get_leverage_state(balls=2, strikes=2) == 'TWO_TWO_COUNT'
    assert strat.get_leverage_state(balls=0, strikes=2) == 'AHEAD_TWO_STRIKES'
    assert strat.get_leverage_state(balls=1, strikes=2) == 'AHEAD_TWO_STRIKES'

    plan = strat.build_plan(balls=2, strikes=2)
    assert plan['strategy_name'] == 'TWO_TWO_BATTLE'
    assert 'Ahead in count' not in plan['rationale']
    assert plan['recommended_zone'] == 'chase-away'
    probs = plan['repertoire_probabilities']
    assert probs['Four-Seam Fastball'] >= 0.08
    assert probs['Power Sinker'] >= 0.08


def test_judge_mclean_at_bat_prevents_four_consecutive_sweepers():
    """Verify that in an at-bat against Aaron Judge, GameEngine recommendations dynamically adapt and prevent repeating sweepers."""
    from backend.database.db import get_player
    from backend.engine.game_engine.main import GameEngine

    pitcher = get_player(1)  # Nolan McLean
    batter = get_player(2)   # Aaron Judge
    home = {'name': 'Home', 'position_players': [batter], 'pitchers': {'starters': [pitcher], 'bullpen': []}}
    away = {'name': 'Away', 'position_players': [batter], 'pitchers': {'starters': [pitcher], 'bullpen': []}}

    game = GameEngine(home, away, 'Home', 'Away', seed=42)
    game.balls = 2
    game.strikes = 2

    # Pitch 1 recommendation (initial 2-2 count)
    rec1 = game.calculate_strategy_and_intent()
    assert rec1['strategy_name'] == 'TWO_TWO_BATTLE'
    assert rec1['recommended_pitch'] == 'Spin Monster Sweeper'
    assert rec1['recommended_zone'] == 'chase-away'

    # Pitch 1 thrown as Sweeper (recorded in current_at_bat_pitches)
    game.current_at_bat_pitches.append({
        'pitch_name': 'Spin Monster Sweeper',
        'target_zone': rec1['recommended_zone'],
        'zone_name': rec1['recommended_zone'],
    })

    # Pitch 2 recommendation must immediately pivot away from Sweeper!
    rec2 = game.calculate_strategy_and_intent()
    assert rec2['recommended_pitch'] != 'Spin Monster Sweeper'
    assert rec2['recommended_pitch'] == 'Spike Curveball'

    # Pitch 2 thrown as Sweeper anyway
    game.current_at_bat_pitches.append({
        'pitch_name': 'Spin Monster Sweeper',
        'target_zone': 'lower-in',
        'zone_name': 'lower-in',
    })

    # Pitch 3 recommendation must strongly suppress Sweeper (< 15%)
    rec3 = game.calculate_strategy_and_intent()
    assert rec3['recommended_pitch'] != 'Spin Monster Sweeper'
    sweeper_w3 = next(p['probability_pct'] for p in rec3['pitch_weights'] if p['pitch_name'] == 'Spin Monster Sweeper')
    assert sweeper_w3 < 15.0

    # Pitch 3 thrown as Sweeper anyway
    game.current_at_bat_pitches.append({
        'pitch_name': 'Spin Monster Sweeper',
        'target_zone': 'lower-away',
        'zone_name': 'lower-away',
    })

    # Pitch 4 recommendation: Sweeper is practically eliminated (< 3%)
    rec4 = game.calculate_strategy_and_intent()
    assert rec4['recommended_pitch'] != 'Spin Monster Sweeper'
    sweeper_w4 = next(p['probability_pct'] for p in rec4['pitch_weights'] if p['pitch_name'] == 'Spin Monster Sweeper')
    assert sweeper_w4 < 3.0


# --- Zone Targeting ---
import random

import pytest

from backend.api.app import create_app
from backend.engine.batting_engine.batter_info.batters import get_effective_batter_side
from backend.engine.game_engine.geometry.gameday_math import (
    CHASE_BORDER_FT,
    ZONE_TARGET_BOUNDS,
    classify_gameday_zone,
    get_max_error_radius_inches,
    get_zone_nominal_target,
    is_rulebook_strike,
    sample_zone_target,
)
from backend.engine.pitching_engine.pitch_execution.calculations import calculate_pitch_delivery

CHASE_ZONES = ("chase-high", "chase-low", "chase-in", "chase-away")
INNER_ZONES = tuple(name for name in ZONE_TARGET_BOUNDS if name not in CHASE_ZONES)


def test_chase_nominal_targets_are_balls():
    for zone in CHASE_ZONES:
        x, z, category = get_zone_nominal_target(zone)
        assert category == "CHASE", zone
        assert not is_rulebook_strike(x, z), zone


def test_corner_bands_match_the_rectangular_classifier():
    # Just outside both the top and glove-side edges: still the shadow band.
    assert classify_gameday_zone(-0.90, 3.60) == "SHADOW"
    # Past one ball width on both edges, but inside two ball widths: chase.
    assert classify_gameday_zone(-1.00, 3.90) == "CHASE"
    # Beyond the chase border: waste.
    assert classify_gameday_zone(-1.30, 4.10) == "WASTE"


def test_chase_center_calls_follow_the_landed_location_without_forcing():
    assert get_max_error_radius_inches(82) == 4.50
    for zone in CHASE_ZONES:
        x, z, _ = get_zone_nominal_target(zone)
        for _ in range(500):
            delivery = calculate_pitch_delivery(
                target_x=x,
                target_z=z,
                command_rating=82,
                pitch_count=0,
                stamina=70,
                intended_zone_cat="CHASE",
            )
            assert delivery["is_strike"] == is_rulebook_strike(
                delivery["realized_x"], delivery["realized_z"]
            ), zone


def test_chase_border_is_two_ball_widths_outside_the_zone():
    assert CHASE_BORDER_FT > 0
    # The outer corners of the chase band are balls, not strikes.
    for x, z in (
        (-0.7083 - CHASE_BORDER_FT, 3.5 + CHASE_BORDER_FT),
        (0.7083 + CHASE_BORDER_FT, 1.5 - CHASE_BORDER_FT),
    ):
        assert not is_rulebook_strike(x, z)


def test_custom_chase_targets_resolve_from_landed_location_end_to_end():
    client = create_app().test_client()
    start_resp = client.post("/api/start_game", json={"home_team_id": 1, "away_team_id": 2})
    assert start_resp.status_code == 200
    game_state = start_resp.get_json()

    saw_ball = False
    for zone in CHASE_ZONES:
        for _ in range(5):
            current_batter = game_state["current_batter"]
            current_pitcher = game_state["current_pitcher"]
            sz_bot = current_batter["sz_bot"]
            sz_top = current_batter["sz_top"]
            batter_side = get_effective_batter_side(
                current_batter, current_pitcher.get("throws", "R")
            )
            x, z, _ = get_zone_nominal_target(
                zone, sz_bot=sz_bot, sz_top=sz_top, batter_side=batter_side
            )
            response = client.post(
                "/api/pitch",
                json={
                    "pitch_intent": "STRIKE",
                    "target_x": x,
                    "target_z": z,
                },
            )
            assert response.status_code == 200
            payload = response.get_json()
            packet = payload["pitch_details"]["gameday_packet"]
            execution = packet["execution"]
            expected_strike = is_rulebook_strike(
                execution["realizedX"],
                execution["realizedZ"],
                sz_bot=sz_bot,
                sz_top=sz_top,
            )
            assert packet["result"]["isStrike"] is expected_strike, (
                zone,
                execution,
            )
            if not expected_strike:
                saw_ball = True
                assert payload["pitch_details"]["actual_zone"].startswith("chase-"), (
                    zone,
                    payload["pitch_details"]["actual_zone"],
                )
            game_state = payload["game_state"]
    assert saw_ball


@pytest.mark.parametrize("zone", INNER_ZONES)
def test_inner_zone_targets_land_inside_the_single_rectangle(zone):
    random.seed(11)
    for _ in range(500):
        x, z, _ = sample_zone_target(zone)
        assert is_rulebook_strike(x, z), (zone, x, z)


@pytest.mark.parametrize("zone", INNER_ZONES)
def test_inner_zone_target_bounds_include_the_edge(zone):
    x_min, x_max, z_min, z_max = ZONE_TARGET_BOUNDS[zone]
    for rx, rz in ((0.0, 0.0), (1.0, 1.0)):
        values = iter([rx, rz])
        x, z, _ = sample_zone_target(zone, rng=lambda: next(values))
        assert x == pytest.approx(x_min if rx == 0.0 else x_max)
        assert z == pytest.approx(z_min if rz == 0.0 else z_max)
        assert is_rulebook_strike(x, z), (zone, x, z)


@pytest.mark.parametrize("zone", CHASE_ZONES)
def test_chase_zone_targets_always_land_outside_the_rectangle(zone):
    random.seed(12)
    for _ in range(500):
        x, z, category = sample_zone_target(zone)
        assert not is_rulebook_strike(x, z), (zone, x, z)
        assert category == "CHASE", (zone, x, z, category)
