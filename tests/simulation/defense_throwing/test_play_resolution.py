import json
import math
from types import SimpleNamespace

import pytest

from backend.engine.batting_engine.contact.contact_outcome import resolve_contact_outcome
from backend.engine.game_engine.fielding_logic import ActiveDefense
from backend.engine.game_engine.physics.ball_flight import TRACE_JSON_BUDGET_BYTES
from backend.engine.game_engine.physics.fielder_throw import BASE_COORDINATES
from backend.engine.game_engine.physics.play_resolution import (
    RELAY_THRESHOLD_FT,
    _base_receiver_id,
    _cutoff_receiver,
    simulate_play,
)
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


def _point_to_segment_distance(px, py, ax, ay, bx, by):
    vx, vy = bx - ax, by - ay
    seg_len_sq = vx * vx + vy * vy
    if seg_len_sq < 1e-9:
        return math.hypot(px - ax, py - ay), 0.0
    u = ((px - ax) * vx + (py - ay) * vy) / seg_len_sq
    proj_x = ax + u * vx
    proj_y = ay + u * vy
    return math.hypot(px - proj_x, py - proj_y), u


def test_relay_threshold_and_cutoff_receiver_rules():
    assert RELAY_THRESHOLD_FT == 165.0
    defense = ActiveDefense.default()

    # HOME: x <= 25 -> SS, x > 25 -> 1B; cap at 120 ft from HOME
    cid, cbase, cxyz = _cutoff_receiver((-150.0, 260.0), 'HOME', defense)
    assert cid == 'SS'
    assert cbase == 'HOME'
    assert math.hypot(cxyz[0], cxyz[1]) == pytest.approx(120.0, abs=0.2)
    assert cxyz[2] == pytest.approx(5.0)

    cid_r, _, cxyz_r = _cutoff_receiver((150.0, 260.0), 'HOME', defense)
    assert cid_r == '1B'
    assert math.hypot(cxyz_r[0], cxyz_r[1]) == pytest.approx(120.0, abs=0.2)

    # 3B: SS if hx <= 0 (LF/left-CF), 2B if hx > 0 (RF/right-CF); cap at 85 ft from 3B
    cid_3b_r, base_3b, cxyz_3b = _cutoff_receiver((144.0, 240.0), '3B', defense)
    assert cid_3b_r == '2B'
    assert base_3b == '3B'
    tx3, ty3, _ = BASE_COORDINATES['3B']
    assert math.hypot(cxyz_3b[0] - tx3, cxyz_3b[1] - ty3) == pytest.approx(85.0, abs=0.2)

    cid_3b_l, _, _ = _cutoff_receiver((-144.0, 240.0), '3B', defense)
    assert cid_3b_l == 'SS'

    # 2B: x <= 0 -> SS, x > 0 -> 2B; cap at 85 ft from 2B
    cid_2b_l, _, cxyz_2b_l = _cutoff_receiver((0.0, 335.0), '2B', defense)
    assert cid_2b_l == 'SS'
    tx2, ty2, _ = BASE_COORDINATES['2B']
    assert math.hypot(cxyz_2b_l[0] - tx2, cxyz_2b_l[1] - ty2) == pytest.approx(85.0, abs=0.2)

    cid_2b_r, _, cxyz_2b_r = _cutoff_receiver((144.0, 240.0), '2B', defense)
    assert cid_2b_r == '2B'
    assert math.hypot(cxyz_2b_r[0] - tx2, cxyz_2b_r[1] - ty2) == pytest.approx(85.0, abs=0.2)

    # Shallow clamp keeps y >= 20.0
    _, _, cxyz_low = _cutoff_receiver((200.0, 5.0), 'HOME', defense)
    assert cxyz_low[1] >= 20.0


def test_rf_single_runner_on_first_uses_aligned_cutoff_and_skips_throw_times_s():
    defense = ActiveDefense.default()
    intercept = SimpleNamespace(
        fielded=True,
        fielder_id='RF',
        fielding_type='GROUND_SCOOP',
        s_intercept=math.hypot(144.0, 240.0),
        t_intercept=3.0,
        intercept_x=144.0,
        intercept_y=240.0,
        intercept_z=0.0,
    )
    sim = simulate_play(
        ball_flight={'t_hang': 1.8},
        intercept=intercept,
        spray_deg=31.0,
        defense=defense,
        runners=(True, False, False),
        batter_speed=75.0,
        outs=0,
        launch_angle_deg=12.0,
        exit_velocity_mph=95.0,
        is_caught_fly=False,
    )
    first_throw = sim['throws'][0]
    assert first_throw['is_cutoff'] is True
    assert first_throw['target_base'] == '2B'
    assert first_throw['receiver_id'] == '2B'
    tp = first_throw['target_point']
    assert tp is not None and len(tp) == 3
    assert [tp[0], tp[1]] != [0.0, 127.3]

    target_base = first_throw['target_base']
    bx, by, _ = BASE_COORDINATES[target_base]
    dist_off_line, u = _point_to_segment_distance(tp[0], tp[1], 144.0, 240.0, bx, by)
    assert dist_off_line < 0.25
    assert 0.0 < u < 1.0

    # Cut-off arrival must not be recorded in throw_times_s
    assert sim['throw_times_s'].get(target_base) != first_throw['ball_arrival_time_s']
    assert target_base not in sim['throw_times_s']

    roles = sim['fielding_roles']
    assert roles['pursuer'] == 'RF'
    assert roles['cutoff'] == {
        'fielder_id': '2B' if target_base == '2B' else ('SS' if target_base in ('3B', 'HOME') else '2B'),
        'target': [tp[0], tp[1]],
        'intended_base': target_base,
    }
    assert roles['covers']['1B']['fielder_id'] == '1B'
    assert roles['covers']['2B']['fielder_id'] == ('2B' if roles['cutoff']['fielder_id'] == 'SS' else 'SS')
    assert '3B' not in roles['covers']
    assert 'HOME' not in roles['covers']


def test_ss_grounder_double_play_never_throws_to_self():
    defense = ActiveDefense.default()
    assert _base_receiver_id('2B', (-30.0, 120.0), defense, exclude_id='SS') == '2B'
    assert _base_receiver_id('2B', (30.0, 120.0), defense, exclude_id='2B') == 'SS'

    intercept = SimpleNamespace(
        fielded=True,
        fielder_id='SS',
        fielding_type='GROUND_SCOOP',
        s_intercept=math.hypot(-30.0, 120.0),
        t_intercept=1.0,
        intercept_x=-30.0,
        intercept_y=120.0,
        intercept_z=0.0,
    )
    sim = simulate_play(
        ball_flight={'t_hang': 0.2},
        intercept=intercept,
        spray_deg=-14.0,
        defense=defense,
        runners=(True, False, False),
        batter_speed=60.0,
        outs=0,
        launch_angle_deg=2.0,
        exit_velocity_mph=92.0,
        is_caught_fly=False,
    )
    assert sim['throws']
    first_throw = sim['throws'][0]
    assert first_throw['thrower_id'] == 'SS'
    assert first_throw['target_base'] == '2B'
    assert first_throw['receiver_id'] == '2B'
    assert first_throw['receiver_id'] != first_throw['thrower_id']
    assert sim['fielding_roles']['pursuer'] == 'SS'
    assert sim['fielding_roles']['covers']['2B']['fielder_id'] == '2B'


def test_deep_cf_flyout_no_runners_targets_aligned_cutoff():
    res = resolve_contact_outcome(95.0, 30.0, 0.0, batter_speed=70.0)
    assert res is not None
    assert res['call'] == 'IN_PLAY_OUT'
    trace = res['batted_ball']
    first_throw = trace['throws'][0]
    assert first_throw['is_cutoff'] is True
    tp = first_throw['target_point']
    assert tp is not None and len(tp) == 3
    assert [tp[0], tp[1]] != [0.0, 127.3]

    ix, iy, _ = trace['intercept_point']
    bx, by, _ = BASE_COORDINATES[first_throw['target_base']]
    dist_off_line, u = _point_to_segment_distance(tp[0], tp[1], ix, iy, bx, by)
    assert dist_off_line < 0.25
    assert 0.0 < u < 1.0

    roles = trace['fielding_roles']
    assert roles['pursuer'] == 'CF'
    assert roles['cutoff'] is not None
    assert roles['cutoff']['fielder_id'] == first_throw['receiver_id']
    assert roles['cutoff']['target'] == [tp[0], tp[1]]
    assert len(json.dumps(trace)) < TRACE_JSON_BUDGET_BYTES


def test_cutoff_throw_delays_for_receiver_eta_with_1_2s_cap():
    from backend.engine.game_engine.physics.play_resolution import _receiver_arrival_eta_s

    fast_players = [
        Player(name='Fast ' + pos, position=pos, ratings={'speed': 85.0, 'fielding': 75.0, 'reaction': 85.0, 'transfer_speed': 90.0, 'arm_strength': 90.0})
        for pos in ('P', '1B', '2B', '3B', 'SS', 'LF', 'CF', 'RF')
    ]
    slow_2b_players = [
        Player(
            name='Slow 2B' if pos == '2B' else 'Fast ' + pos,
            position=pos,
            ratings=(
                {'speed': 10.0, 'fielding': 65.0, 'reaction': 10.0}
                if pos == '2B'
                else {'speed': 85.0, 'fielding': 75.0, 'reaction': 85.0, 'transfer_speed': 90.0, 'arm_strength': 90.0}
            ),
        )
        for pos in ('P', '1B', '2B', '3B', 'SS', 'LF', 'CF', 'RF')
    ]
    fast_def = ActiveDefense.from_lineup(fast_players)
    slow_def = ActiveDefense.from_lineup(slow_2b_players)

    eta_fast = _receiver_arrival_eta_s(fast_def.get_fielder('2B'), (66.9, 179.7))
    eta_slow = _receiver_arrival_eta_s(slow_def.get_fielder('2B'), (66.9, 179.7))
    assert eta_slow > eta_fast + 0.5

    intercept = SimpleNamespace(
        fielded=True,
        fielder_id='RF',
        fielding_type='GROUND_SCOOP',
        s_intercept=math.hypot(144.0, 240.0),
        t_intercept=1.2,
        intercept_x=144.0,
        intercept_y=240.0,
        intercept_z=0.0,
    )
    sim_fast = simulate_play(
        ball_flight={'t_hang': 1.0},
        intercept=intercept,
        spray_deg=31.0,
        defense=fast_def,
        runners=(True, False, False),
        launch_angle_deg=12.0,
        exit_velocity_mph=95.0,
        is_caught_fly=False,
    )
    sim_slow = simulate_play(
        ball_flight={'t_hang': 1.0},
        intercept=intercept,
        spray_deg=31.0,
        defense=slow_def,
        runners=(True, False, False),
        launch_angle_deg=12.0,
        exit_velocity_mph=95.0,
        is_caught_fly=False,
    )
    t_fast = sim_fast['throws'][0]
    t_slow = sim_slow['throws'][0]
    assert t_fast['is_cutoff'] is True
    assert t_slow['is_cutoff'] is True
    assert t_slow['throw_start_time_s'] > t_fast['throw_start_time_s']
    assert t_slow['ball_arrival_time_s'] > t_fast['ball_arrival_time_s']
    assert t_slow['ball_arrival_time_s'] - t_fast['ball_arrival_time_s'] <= 1.2 + 0.05


def test_batted_ball_trace_with_fielding_roles_stays_under_budget():
    cases = [
        (95.0, 30.0, 0.0, (False, False, False), 0),
        (92.0, 2.0, -18.0, (True, False, False), 0),
        (104.0, 20.0, -24.0, (True, True, True), 0),
        (104.0, 16.0, -15.0, (False, False, False), 0),
        (100.0, 38.0, -16.0, (True, False, False), 0),
    ]
    for ev, la, sp, runners, outs in cases:
        res = resolve_contact_outcome(ev, la, sp, runners=runners, outs=outs)
        assert res is not None
        trace = res['batted_ball']
        assert 'fielding_roles' in trace
        assert len(json.dumps(trace)) < TRACE_JSON_BUDGET_BYTES


def test_cutoff_throw_never_records_premature_out_at_cutoff_spot():
    from backend.engine.game_engine.physics.play_resolution import _PlaySimulator

    defense = ActiveDefense.default()
    intercept = SimpleNamespace(
        fielded=True,
        fielder_id='RF',
        fielding_type='ROUTINE_FLY_CATCH',
        s_intercept=math.hypot(140.0, 260.0),
        t_intercept=3.2,
        intercept_x=140.0,
        intercept_y=260.0,
        intercept_z=5.0,
    )
    sim = _PlaySimulator(
        ball_flight={'t_hang': 3.2},
        intercept=intercept,
        defense=defense,
        bases={'third': {'id': 'r3', 'name': 'R3', 'speed': 55}},
        runners=None,
        batter_runner=None,
        batter_speed=40.0,
        outs=0,
        inning=1,
        score_diff=0,
        batting_aggression=0.5,
        launch_angle_deg=22.0,
        exit_velocity_mph=95.0,
        is_caught_fly=True,
    )
    r3 = next(r for r in sim.runners if r.role == 'BASE_RUNNER')
    sim._schedule_leg(r3, 'HOME', start_time=3.2, duration=3.8, reason='tag_up', is_force=False, is_tag=True)
    sim.possession = {'fielder_id': 'RF', 'x': 140.0, 'y': 260.0, 'z': 5.0, 'time': 3.2}
    sim._defense_act(3.2)

    assert len(sim.throws) == 1
    seg1 = sim.throws[0]
    assert seg1['is_cutoff'] is True
    assert seg1['receiver_id'] == '1B'
    assert seg1['target_base'] == 'HOME'
    assert seg1['out_attempt'] is False

    sim._handle_throw_arrive(seg1, seg1['ball_arrival_time_s'])
    assert sim.outs_recorded == 0
    assert r3.status == 'RUNNING'
    assert r3.out_base is None


def test_beaten_outfield_throw_routes_through_lead_runner_cutoff():
    defense = ActiveDefense.default()

    # CF sac fly (R3 tagging HOME): CF -> SS (HOME cutoff), not 2B
    cf_sf = resolve_contact_outcome(
        95.0, 32.0, 2.0, defense=defense,
        base_runners={'third': {'id': 'r3', 'name': 'R3', 'speed': 75}}, outs=0,
    )
    t_cf = cf_sf['batted_ball']['throws'][0]
    assert t_cf['is_cutoff'] is True
    assert t_cf['target_base'] == 'HOME'
    assert t_cf['receiver_id'] == 'SS'

    # RF sac fly (R3 tagging HOME): RF -> 1B (HOME cutoff), not 2B
    rf_sf = resolve_contact_outcome(
        96.0, 30.0, 28.0, defense=defense,
        base_runners={'third': {'id': 'r3', 'name': 'R3', 'speed': 85}}, outs=0,
    )
    t_rf = rf_sf['batted_ball']['throws'][0]
    assert t_rf['is_cutoff'] is True
    assert t_rf['target_base'] == 'HOME'
    assert t_rf['receiver_id'] == '1B'

    # RF single (R1 heading 3B): RF -> 2B (3B cutoff), SS covers 2B
    rf_1b = resolve_contact_outcome(
        96.0, 14.0, 30.0, defense=defense,
        base_runners={'first': {'id': 'r1', 'name': 'R1', 'speed': 70}}, outs=0,
    )
    t_rf1 = rf_1b['batted_ball']['throws'][0]
    assert t_rf1['is_cutoff'] is True
    assert t_rf1['target_base'] == '3B'
    assert t_rf1['receiver_id'] == '2B'
    assert rf_1b['batted_ball']['fielding_roles']['covers']['2B']['fielder_id'] == 'SS'

    # LF single (R1 holds at 2B, batter to 1B): LF -> SS cutoff, 2B covers 2B
    lf_1b = resolve_contact_outcome(
        96.0, 14.0, -30.0, defense=defense,
        base_runners={'first': {'id': 'r1', 'name': 'R1', 'speed': 70}}, outs=0,
    )
    t_lf1 = lf_1b['batted_ball']['throws'][0]
    assert t_lf1['is_cutoff'] is True
    assert t_lf1['receiver_id'] == 'SS'
    assert lf_1b['batted_ball']['fielding_roles']['covers']['2B']['fielder_id'] == '2B'


def test_fielding_roles_covers_only_bases_with_runners_heading_there():
    defense = ActiveDefense.default()

    empty_fly = resolve_contact_outcome(95.0, 32.0, 0.0, defense=defense, outs=0)
    empty_covers = empty_fly['batted_ball']['fielding_roles']['covers']
    assert empty_covers == {}


def test_1b_grounder_throws_to_pitcher_when_far_and_forwards_unassisted_when_close():
    defense = ActiveDefense.default()

    # > 12 ft from bag: 1B throws to P covering 1B (never 1B -> 1B)
    far_1b = resolve_contact_outcome(88.0, -2.0, 32.0, defense=defense, outs=0)
    t_far = far_1b['batted_ball']['throws'][0]
    assert t_far['thrower_id'] == '1B'
    assert t_far['target_base'] == '1B'
    assert t_far['receiver_id'] == 'P'
    assert not t_far.get('is_unassisted')
    assert far_1b['batted_ball']['fielding_roles']['covers']['1B']['fielder_id'] == 'P'

    # 1B-2B-1B DP: relay back to 1B also goes to P covering 1B
    dp_1b = resolve_contact_outcome(
        88.0, -2.0, 32.0, defense=defense,
        base_runners={'first': {'id': 'r1', 'name': 'R1', 'speed': 70}}, outs=0,
    )
    throws_dp = dp_1b['batted_ball']['throws']
    assert len(throws_dp) == 2
    assert (throws_dp[0]['thrower_id'], throws_dp[0]['receiver_id'], throws_dp[0]['target_base']) == ('1B', '2B', '2B')
    assert (throws_dp[1]['thrower_id'], throws_dp[1]['receiver_id'], throws_dp[1]['target_base']) == ('2B', 'P', '1B')

    # <= 12 ft from bag: true unassisted 1B step forwards is_unassisted=True
    close_intercept = SimpleNamespace(
        fielded=True,
        fielder_id='1B',
        fielding_type='GROUND_SCOOP',
        s_intercept=math.hypot(60.0, 70.0),
        t_intercept=0.8,
        intercept_x=60.0,
        intercept_y=70.0,
        intercept_z=0.0,
    )
    sim_unassisted = simulate_play(
        ball_flight={'t_hang': 0.2},
        intercept=close_intercept,
        spray_deg=40.6,
        defense=defense,
        runners=(False, False, False),
        batter_speed=70.0,
        outs=0,
        launch_angle_deg=-2.0,
        exit_velocity_mph=85.0,
        is_caught_fly=False,
    )
    t_un = sim_unassisted['throws'][0]
    assert t_un['thrower_id'] == '1B'
    assert t_un['receiver_id'] == '1B'
    assert t_un['target_base'] == '1B'
    assert t_un['is_unassisted'] is True

    cf_sf = resolve_contact_outcome(
        95.0, 32.0, 2.0, defense=defense,
        base_runners={'third': {'id': 'r3', 'name': 'R3', 'speed': 75}}, outs=0,
    )
    sf_covers = cf_sf['batted_ball']['fielding_roles']['covers']
    assert 'HOME' in sf_covers
    assert '3B' not in sf_covers
    assert '2B' not in sf_covers


def test_3b_and_home_covers_swap_when_3b_or_catcher_is_pursuer():
    from backend.engine.game_engine.physics.play_resolution import _PlaySimulator

    defense = ActiveDefense.default()

    assert _base_receiver_id('3B', (-60.0, 90.0), defense, exclude_id='3B') == 'SS'
    assert _base_receiver_id('HOME', (0.0, 15.0), defense, exclude_id='C') == 'P'

    # 3B fields a ball with active 3B base (no 2B active) -> SS covers 3B
    intercept_3b = SimpleNamespace(
        fielded=True,
        fielder_id='3B',
        fielding_type='LINE_DRIVE_STOP',
        s_intercept=math.hypot(-55.0, 90.0),
        t_intercept=0.8,
        intercept_x=-55.0,
        intercept_y=90.0,
        intercept_z=0.0,
    )
    sim_3b = _PlaySimulator(
        ball_flight={'t_hang': 0.5},
        intercept=intercept_3b,
        defense=defense,
        bases={'second': {'id': 'r2', 'name': 'R2', 'speed': 70}},
        runners=None,
        batter_runner=None,
        batter_speed=60.0,
        outs=0,
        inning=1,
        score_diff=0,
        batting_aggression=0.5,
        launch_angle_deg=10.0,
        exit_velocity_mph=85.0,
        is_caught_fly=False,
    )
    out_3b = sim_3b._run()
    covers_3b = out_3b['fielding_roles']['covers']
    assert covers_3b['3B']['fielder_id'] == 'SS'
    assert covers_3b['1B']['fielder_id'] == '1B'

    # 3B fields a ball with 1B & 2B occupied (SS covers 2B) -> P covers 3B (no double-book)
    sim_3b_loaded = _PlaySimulator(
        ball_flight={'t_hang': 0.2},
        intercept=intercept_3b,
        defense=defense,
        bases={
            'first': {'id': 'r1', 'name': 'R1', 'speed': 70},
            'second': {'id': 'r2', 'name': 'R2', 'speed': 70},
        },
        runners=None,
        batter_runner=None,
        batter_speed=60.0,
        outs=0,
        inning=1,
        score_diff=0,
        batting_aggression=0.5,
        launch_angle_deg=-3.0,
        exit_velocity_mph=85.0,
        is_caught_fly=False,
    )
    out_3b_loaded = sim_3b_loaded._run()
    covers_3b_loaded = out_3b_loaded['fielding_roles']['covers']
    assert covers_3b_loaded['3B']['fielder_id'] != '3B'
    assigned_3b = [v['fielder_id'] for v in covers_3b_loaded.values()]
    assert len(assigned_3b) == len(set(assigned_3b))

    # C fields a bases-loaded grounder with active HOME base -> P covers HOME
    intercept_c = SimpleNamespace(
        fielded=True,
        fielder_id='C',
        fielding_type='GROUND_SCOOP',
        s_intercept=math.hypot(5.0, 18.0),
        t_intercept=0.6,
        intercept_x=5.0,
        intercept_y=18.0,
        intercept_z=0.0,
    )
    sim_c = _PlaySimulator(
        ball_flight={'t_hang': 0.2},
        intercept=intercept_c,
        defense=defense,
        bases={
            'first': {'id': 'r1', 'name': 'R1', 'speed': 70},
            'second': {'id': 'r2', 'name': 'R2', 'speed': 70},
            'third': {'id': 'r3', 'name': 'R3', 'speed': 70},
        },
        runners=None,
        batter_runner=None,
        batter_speed=60.0,
        outs=0,
        inning=1,
        score_diff=0,
        batting_aggression=0.5,
        launch_angle_deg=-5.0,
        exit_velocity_mph=75.0,
        is_caught_fly=False,
    )
    out_c = sim_c._run()
    covers_c = out_c['fielding_roles']['covers']
    assert covers_c['HOME']['fielder_id'] == 'P'
    assert covers_c['1B']['fielder_id'] == '1B'
