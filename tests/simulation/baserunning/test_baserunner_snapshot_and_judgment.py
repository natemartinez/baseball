from dataclasses import FrozenInstanceError
import random
from types import SimpleNamespace

import pytest

from backend.engine.game_engine.game_logic.base_running import resolve_baserunning
from backend.engine.game_engine.game_logic.baserunning_decisions import (
    MIN_ELIGIBILITY_SPEED_PRODUCT,
    Baserunner,
    RunnerDecisionError,
    plan_runner_decisions,
    throw_time_to_base,
)


def _player(**overrides):
    data = {
        'id': 7,
        'name': 'Speedy',
        'jersey_number': 12,
        'number': '12',
        'position': 'CF',
        'team': 'NYY',
        'bats': 'R',
        'handedness': 'R',
        'speed': 99,
        'ratings': {'speed': 99.0, 'power': 70.0},
        'zones': {'heart': 0.5},
        'traits': ['Aggressive'],
        'vitals': {'bats': 'R', 'throws': 'R', 'handedness': 'R'},
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def _clean_single(**overrides):
    data = {
        'is_clean_hit': True,
        'fielder_id': 'RF',
        'fielding_type': 'RUNNING_CATCH',
        'distance_ft': 200.0,
        'landing_x_ft': 80.0,
        'landing_y_ft': 180.0,
        'hang_time_s': 3.5,
        'throw_times_s': {'3B': 6.8, 'HOME': 6.8},
    }
    data.update(overrides)
    return data


def _runner_dict(runner_id=2, name='Runner', speed=85):
    return {'id': runner_id, 'name': name, 'speed': speed}


def test_baserunner_snapshot_is_frozen_and_copied_from_player():
    player = _player()
    runner = Baserunner.from_player(player, team='Away')
    player.name = 'Changed'
    player.ratings['speed'] = 10.0
    player.zones['heart'] = 0.1
    player.traits.append('Cautious')

    assert runner.name == 'Speedy'
    assert runner.team == 'Away'
    assert runner.speed == 99.0
    assert runner.ratings['speed'] == 99.0
    assert runner.zones['heart'] == 0.5
    assert runner.traits == ('Aggressive',)
    assert runner.to_dict() == {
        'id': 7,
        'name': 'Speedy',
        'jersey_number': 12,
        'position': 'CF',
        'team': 'Away',
        'speed': 99.0,
    }
    with pytest.raises(FrozenInstanceError):
        runner.speed = 80.0  # type: ignore[misc]
    with pytest.raises(TypeError):
        runner.ratings['speed'] = 80.0  # type: ignore[index]


def test_legacy_dict_coercion_defaults_and_mapping_compatibility():
    runner = Baserunner.from_dict({'id': 3, 'name': 'Legacy'})
    assert runner.speed == 65.0
    assert runner.jersey_number == 99
    assert runner['name'] == 'Legacy'
    assert 'speed' in runner
    assert runner == {'id': 3, 'name': 'Legacy', 'speed': 65.0}


def test_infield_chopper_with_99_speed_is_hard_gated_no_decision():
    runner = _runner_dict(2, 'Fast', 99)
    bases = {'first': runner, 'second': None, 'third': None}
    chopper = {
        'is_clean_hit': True,
        'fielder_id': 'SS',
        'fielding_type': 'GROUND_SCOOP',
        'distance_ft': 120.0,
        'landing_x_ft': 30.0,
        'landing_y_ft': 115.0,
        'hang_time_s': 1.2,
        'throw_times_s': {'3B': 4.5},
    }
    assert plan_runner_decisions(bases, _runner_dict(10, 'Batter', 70), 0, 'SINGLE', batted_ball=chopper) == []
    result = resolve_baserunning(bases, {'id': 10, 'name': 'Batter', 'speed': 70}, 0, 'SINGLE', batted_ball=chopper)
    assert result.outs_recorded == 0
    assert result.bases['third'] is None
    assert result.bases['second'].id == 2


def test_clean_shallow_single_99_runner_can_take_third_but_batter_runner_cannot():
    runner = _runner_dict(2, 'Fast', 99)
    bases = {'first': runner, 'second': None, 'third': None}
    batted = _clean_single(throw_times_s={'3B': 6.8, 'HOME': 6.0})
    decisions = plan_runner_decisions(
        bases,
        _runner_dict(10, 'Batter', 99),
        0,
        'SINGLE',
        batted_ball=batted,
    )
    assert len(decisions) == 1
    decision = decisions[0]
    assert decision.decision_id == 'first:third:2'
    assert decision.kind == 'EXTRA_BASE'
    assert decision.auto_intent == 'ADVANCE'
    result = resolve_baserunning(bases, {'id': 10, 'name': 'Batter', 'speed': 99}, 0, 'SINGLE', batted_ball=batted)
    assert result.outs_recorded == 0
    assert result.bases['third'].id == 2
    # Batter-runner stretch decisions are out of scope; empty bases has no decision.
    assert plan_runner_decisions({'first': None, 'second': None, 'third': None}, {'id': 10, 'name': 'Batter', 'speed': 99}, 0, 'SINGLE', batted_ball=batted) == []


def test_strong_arm_outfielder_reduces_gap_double_margin():
    batted = {
        'is_clean_hit': True,
        'fielder_id': 'LF',
        'fielding_type': 'RUNNING_CATCH',
        'distance_ft': 350.0,
        'landing_x_ft': -65.0,
        'landing_y_ft': 350.0,
        'hang_time_s': 5.4,
    }
    runner = _runner_dict(2, 'Runner', 85)
    bases = {'first': runner, 'second': None, 'third': None}
    weak = plan_runner_decisions(bases, _runner_dict(10, 'Batter', 70), 0, 'DOUBLE', batted_ball=batted, defense={'arms': {'LF': 35.0}})
    strong = plan_runner_decisions(bases, _runner_dict(10, 'Batter', 70), 0, 'DOUBLE', batted_ball=batted, defense={'arms': {'LF': 95.0}})
    assert len(weak) == 1 and len(strong) == 1
    assert strong[0].margin_s < weak[0].margin_s
    assert throw_time_to_base(batted, 'HOME', {'arms': {'LF': 95.0}}) < throw_time_to_base(batted, 'HOME', {'arms': {'LF': 65.0}})


def test_eligibility_threshold_is_66_and_aggression_modulates_gate():
    assert MIN_ELIGIBILITY_SPEED_PRODUCT == 66.0
    batted = _clean_single(throw_times_s={'3B': 6.8})
    bases = {'first': _runner_dict(2, 'A', 65), 'second': None, 'third': None}
    slow = plan_runner_decisions(bases, _runner_dict(10, 'Batter', 70), 0, 'SINGLE', batted_ball=batted, batting_aggression=1.0)
    assert slow[0].auto_intent == 'HOLD'
    fast = plan_runner_decisions(
        {'first': _runner_dict(2, 'A', 66), 'second': None, 'third': None},
        _runner_dict(10, 'Batter', 70), 0, 'SINGLE', batted_ball=batted, batting_aggression=1.0,
    )
    assert fast[0].auto_intent == 'ADVANCE'


def test_manual_slow_runner_override_can_lose_race_and_return_holds():
    batted = _clean_single(throw_times_s={'3B': 6.0})
    bases = {'first': _runner_dict(2, 'Slow', 40), 'second': None, 'third': None}
    decisions = plan_runner_decisions(bases, _runner_dict(10, 'Batter', 70), 0, 'SINGLE', batted_ball=batted)
    assert decisions[0].auto_intent == 'HOLD'
    decision_id = decisions[0].decision_id
    out = resolve_baserunning(
        bases, {'id': 10, 'name': 'Batter', 'speed': 70}, 0, 'SINGLE',
        batted_ball=batted, runner_decisions={decision_id: 'ADVANCE'},
    )
    assert out.outs_recorded == 1
    assert out.out_runners and out.out_runners[0].name == 'Slow'
    held = resolve_baserunning(
        bases, {'id': 10, 'name': 'Batter', 'speed': 70}, 0, 'SINGLE',
        batted_ball=batted, runner_decisions={decision_id: 'RETURN'},
    )
    assert held.outs_recorded == 0
    assert held.bases['second'].name == 'Slow'


def test_tag_up_hard_gates_shallow_popup_two_outs_and_target_occupation():
    third = _runner_dict(3, 'Third', 70)
    second = _runner_dict(2, 'Second', 85)
    bases = {'first': None, 'second': second, 'third': third}
    shallow = {
        'is_clean_hit': False,
        'fielder_id': 'LF',
        'fielding_type': 'ROUTINE_FLY_CATCH',
        'distance_ft': 200.0,
        'launch_angle_deg': 30.0,
        'throw_times_s': {'HOME': 6.0},
    }
    assert plan_runner_decisions(bases, _runner_dict(10, 'Batter', 70), 0, 'IN_PLAY_OUT', batted_ball=shallow) == []
    assert plan_runner_decisions(bases, _runner_dict(10, 'Batter', 70), 2, 'IN_PLAY_OUT', batted_ball=shallow) == []

    strong_deep = {
        'is_clean_hit': False,
        'fielder_id': 'CF',
        'fielding_type': 'ROUTINE_FLY_CATCH',
        'distance_ft': 320.0,
        'launch_angle_deg': 28.0,
        'throw_times_s': {'HOME': 3.5, '3B': 5.0},
    }
    # Third runner holds against a strong throw, so second base is occupied and
    # the second runner gets no tag-up decision.
    decisions = plan_runner_decisions(bases, _runner_dict(10, 'Batter', 70), 0, 'IN_PLAY_OUT', batted_ball=strong_deep)
    assert [d.decision_id for d in decisions] == ['third:HOME:3']
    assert decisions[0].auto_intent == 'HOLD'

    with pytest.raises(RunnerDecisionError):
        resolve_baserunning(
            {'first': None, 'second': second, 'third': third},
            {'id': 10, 'name': 'Batter', 'speed': 70}, 0, 'IN_PLAY_OUT',
            batted_ball=strong_deep,
            runner_decisions={'third:HOME:3': 'ADVANCE'},
        )


def test_close_call_judgment_is_seeded_and_deterministic():
    batted = _clean_single(throw_times_s={'3B': 6.25})
    bases = {'first': _runner_dict(2, 'Close', 95), 'second': None, 'third': None}
    first = plan_runner_decisions(bases, _runner_dict(10, 'Batter', 70), 0, 'SINGLE', batted_ball=batted, rng=random.Random(11))
    second = plan_runner_decisions(bases, _runner_dict(10, 'Batter', 70), 0, 'SINGLE', batted_ball=batted, rng=random.Random(11))
    assert first[0].auto_intent == second[0].auto_intent
    assert first[0].margin_s == pytest.approx(second[0].margin_s)
