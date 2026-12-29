import pytest

from backend.engine.batting_engine.contact.contact_outcome import resolve_contact_outcome
from backend.engine.game_engine.fielding_logic import ActiveDefense
from backend.engine.models.player import Player

ELIGIBLE_RECEIVERS = {'3B', 'SS', '2B', '1B', 'C', 'P'}


def test_play_ends_after_infielder_possession_and_settle_window():
    res = resolve_contact_outcome(92.0, 2.0, -18.0, batter_speed=65.0)
    assert res is not None
    assert res['call'] == 'IN_PLAY_OUT'
    trace = res['batted_ball']
    throws = trace['throws']
    assert throws
    assert all(throw['receiver_id'] in ELIGIBLE_RECEIVERS for throw in throws)
    possession = trace['possession']
    assert possession['eligible_infielder'] is True
    assert possession['fielder_id'] in ELIGIBLE_RECEIVERS
    assert trace['settle_window_s'] == pytest.approx(0.5)
    assert trace['play_end_time_s'] == pytest.approx(
        possession['possession_time_s'] + 0.5,
        abs=0.05,
    )
    assert possession['settle_end_time_s'] == pytest.approx(trace['play_end_time_s'], abs=0.001)


def test_infield_single_throw_still_ends_in_infielder_possession_and_settle():
    res = resolve_contact_outcome(48.0, 2.0, -17.0, batter_speed=98.0)
    assert res is not None
    assert res['call'] == 'SINGLE'
    trace = res['batted_ball']
    throws = trace['throws']
    assert len(throws) == 1
    assert throws[0]['receiver_id'] in ELIGIBLE_RECEIVERS
    assert throws[0]['is_out'] is False
    assert throws[0]['runner_arrival_time_s'] < throws[0]['ball_arrival_time_s']
    assert trace['possession']['eligible_infielder'] is True
    assert trace['settle_window_s'] == pytest.approx(2.5)
    assert trace['play_end_time_s'] == pytest.approx(
        trace['possession']['possession_time_s'] + 2.5,
        abs=0.05,
    )
    assert trace['play_end_time_s'] > throws[0]['ball_arrival_time_s']


def test_caught_fly_throws_in_to_infielder_and_settles():
    res = resolve_contact_outcome(95.0, 30.0, 0.0, batter_speed=70.0)
    assert res is not None
    assert res['call'] == 'IN_PLAY_OUT'
    trace = res['batted_ball']
    throws = trace['throws']
    assert throws
    assert all(throw['receiver_id'] in ELIGIBLE_RECEIVERS for throw in throws)
    assert trace['possession']['eligible_infielder'] is True
    assert trace['settle_window_s'] == pytest.approx(0.5)
    assert trace['play_end_time_s'] == pytest.approx(
        throws[-1]['ball_arrival_time_s'] + 0.5,
        abs=0.05,
    )
    assert trace['throw'] is None


def test_deep_hit_race_is_deterministic_and_receiver_eligible():
    first = resolve_contact_outcome(104.0, 16.0, -15.0, batter_speed=95.0)
    second = resolve_contact_outcome(104.0, 16.0, -15.0, batter_speed=95.0)
    assert first == second
    assert first is not None
    assert first['call'] in ('DOUBLE', 'TRIPLE')
    trace = first['batted_ball']
    assert trace['throws']
    assert all(throw['receiver_id'] in ELIGIBLE_RECEIVERS for throw in trace['throws'])
    assert trace['possession']['eligible_infielder'] is True
    assert trace['settle_window_s'] == pytest.approx(2.5)
    assert trace['play_end_time_s'] >= trace['hang_time_s'] + 2.5


def test_settle_stays_2_5_when_a_baserunner_remains_on_base():
    res = resolve_contact_outcome(
        92.0,
        2.0,
        -18.0,
        batter_speed=65.0,
        runners=(False, True, False),
    )
    assert res is not None
    assert res['call'] in ('IN_PLAY_OUT', 'FIELDERS_CHOICE', 'DOUBLE_PLAY')
    trace = res['batted_ball']
    assert trace['settle_window_s'] == pytest.approx(2.5)
    assert trace['play_end_time_s'] >= trace['hang_time_s'] + 2.5


def test_third_out_on_play_ends_immediately_without_settle_wait():
    res = resolve_contact_outcome(
        92.0, 2.0, -18.0, batter_speed=65.0, outs=2
    )
    assert res is not None
    assert res['call'] in ('IN_PLAY_OUT', 'DOUBLE_PLAY', 'FIELDERS_CHOICE')
    trace = res['batted_ball']
    throws = trace['throws']
    assert throws
    final_out_time = throws[-1]['ball_arrival_time_s']
    assert trace['play_end_time_s'] == pytest.approx(final_out_time, abs=0.001)
    assert trace['possession']['settle_end_time_s'] is None


def test_caught_fly_third_out_ends_at_catch_time():
    res = resolve_contact_outcome(95.0, 30.0, 0.0, batter_speed=70.0, outs=2)
    assert res is not None
    assert res['call'] == 'IN_PLAY_OUT'
    trace = res['batted_ball']
    assert trace['play_end_time_s'] == pytest.approx(trace['hang_time_s'], abs=0.001)
    assert trace['throws'] == []


def test_throw_error_is_scored_and_recovery_still_settles():
    bad_fielders = [
        Player(
            name='Bad Arm ' + pos,
            position=pos,
            ratings={
                'speed': 65.0,
                'fielding': 85.0,
                'arm_accuracy': 1.0,
                'body_control': 1.0,
                'transfer_speed': 65.0,
                'arm_strength': 65.0,
            },
        )
        for pos in ('P', '1B', '2B', '3B', 'SS', 'LF', 'CF', 'RF')
    ]
    defense = ActiveDefense.from_lineup(bad_fielders)
    res = resolve_contact_outcome(92.0, 2.0, -18.0, defense=defense)
    assert res is not None
    assert res['call'] == 'ERROR'
    trace = res['batted_ball']
    assert trace['throw']['is_error'] is True
    assert trace['throw']['error_type']
    assert trace['possession']['eligible_infielder'] is True
    assert trace['play_end_time_s'] > trace['hang_time_s']


def test_home_run_and_uncaught_foul_skip_throw_timeline():
    home_run = resolve_contact_outcome(110.0, 30.0, 0.0)
    assert home_run['call'] == 'HOME_RUN'
    assert home_run['batted_ball'].get('throws') is None
    assert home_run['batted_ball'].get('play_end_time_s') is None

    foul = resolve_contact_outcome(95.0, 20.0, 60.0)
    assert foul['call'] == 'FOUL'
    assert foul['batted_ball'].get('throws') is None
    assert foul['batted_ball'].get('play_end_time_s') is None
