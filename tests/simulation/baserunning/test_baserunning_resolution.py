"""Target functionality tests for the unified baserunning resolver."""

import copy
from unittest.mock import MagicMock

from backend.engine.game_engine.game_logic.base_running import (
    BaserunningResult,
    resolve_baserunning,
)
from backend.engine.game_engine.game_logic.batter_stats import BatterStatsTracker
from backend.engine.game_engine.game_logic.state_mutator import (
    GameSnapshot,
    apply_activity,
)

BATTER = {"id": 10, "name": "Batter", "jersey_number": 7, "position": "RF", "team": "Away", "speed": 70}


def _runner(rid, name, speed=70):
    return {
        "id": rid,
        "name": name,
        "jersey_number": rid,
        "position": "CF",
        "team": "Away",
        "speed": speed,
    }


def _empty():
    return {"first": None, "second": None, "third": None}


def _snapshot(bases=None, outs=0):
    return GameSnapshot(
        balls=0,
        strikes=0,
        outs=outs,
        bases=bases or _empty(),
        score={"Home": 0, "Away": 0},
        top_bottom="TOP",
        inning=1,
        game_over=False,
    )


def _activity(result, batted_ball=None):
    activity = MagicMock()
    activity.pitch_result = result
    activity.is_strike = False
    activity.spray_angle_deg = None
    activity.batted_ball = batted_ball
    activity.call = result
    activity.description = ""
    activity.decision = "SWING"
    activity.exit_velocity_mph = 95.0
    activity.launch_angle_deg = 12.0
    return activity


def test_bases_loaded_double_scores_two_and_places_runners():
    r3, r2, r1 = _runner(3, "Third"), _runner(2, "Second"), _runner(1, "First")
    bases = {"first": r1, "second": r2, "third": r3}
    result = resolve_baserunning(bases, BATTER, 0, "DOUBLE")
    assert isinstance(result, BaserunningResult)
    assert result.runs == 2
    assert result.rbi == 2
    assert [r["name"] for r in result.run_scorers] == ["Third", "Second"]
    assert result.bases["third"] == r1
    assert result.bases["second"] == BATTER
    assert result.bases["first"] is None
    assert result.outs_recorded == 0


def test_bases_loaded_triple_clears_bases_and_scores_three():
    r3, r2, r1 = _runner(3, "Third"), _runner(2, "Second"), _runner(1, "First")
    bases = {"first": r1, "second": r2, "third": r3}
    result = resolve_baserunning(bases, BATTER, 0, "TRIPLE")
    assert result.runs == 3
    assert result.rbi == 3
    assert result.bases["third"] == BATTER
    assert result.bases["second"] is None
    assert result.bases["first"] is None


def test_single_advances_runners_one_base_and_scores_from_third():
    runner1 = _runner(1, "First")
    runner3 = _runner(3, "Third")
    bases = {"first": runner1, "second": None, "third": runner3}
    result = resolve_baserunning(bases, BATTER, 0, "SINGLE")
    assert result.runs == 1
    assert result.rbi == 1
    assert result.bases["first"] == BATTER
    assert result.bases["second"] == runner1
    assert result.bases["third"] is None


def test_baserunning_resolver_does_not_mutate_inputs():
    runner1 = _runner(1, "First")
    bases = {"first": runner1, "second": None, "third": None}
    before = copy.deepcopy(bases)
    resolve_baserunning(bases, BATTER, 0, "SINGLE")
    assert bases == before


def test_walk_forces_bases_loaded_run():
    r1, r2, r3 = _runner(1, "First"), _runner(2, "Second"), _runner(3, "Third")
    bases = {"first": r1, "second": r2, "third": r3}
    result = resolve_baserunning(bases, BATTER, 0, "WALK")
    assert result.runs == 1
    assert result.rbi == 1
    assert result.bases["first"] == BATTER
    assert result.bases["second"] == r1
    assert result.bases["third"] == r2
    assert result.outs_recorded == 0


def test_fast_runner_scores_from_second_on_single_weak_arm():
    fast = _runner(2, "Speedster", speed=95)
    bases = {"first": None, "second": fast, "third": None}
    batted = {
        "is_clean_hit": True,
        "fielder_id": "RF",
        "fielding_type": "GROUND_SCOOP",
        "distance_ft": 250.0,
        "landing_x_ft": 150.0,
        "landing_y_ft": 200.0,
        "hang_time_s": 2.5,
        "throw_times_s": {"HOME": 6.5},
    }
    result = resolve_baserunning(
        bases, BATTER, 0, "SINGLE", batted_ball=batted, defense={"arms": {"RF": 35.0}}
    )
    assert result.runs == 1
    assert result.bases["first"] == BATTER
    assert result.bases["second"] is None
    assert result.bases["third"] is None
    assert any(e.get("reason") == "extra_base" for e in result.events)


def test_slow_runner_holds_at_third_on_single():
    slow = _runner(2, "Slowpoke", speed=20)
    bases = {"first": None, "second": slow, "third": None}
    batted = {
        "is_clean_hit": True,
        "fielder_id": "RF",
        "distance_ft": 250.0,
        "landing_x_ft": 150.0,
        "landing_y_ft": 200.0,
        "hang_time_s": 2.5,
        "throw_times_s": {"HOME": 3.0},
    }
    result = resolve_baserunning(bases, BATTER, 0, "SINGLE", batted_ball=batted)
    assert result.runs == 0
    assert result.outs_recorded == 0
    assert result.bases["third"] == slow
    assert result.bases["first"] == BATTER


def test_runner_thrown_out_attempting_extra_base():
    fast = _runner(2, "Thrown Out", speed=95)
    bases = {"first": None, "second": fast, "third": None}
    batted = {
        "is_clean_hit": True,
        "fielder_id": "RF",
        "distance_ft": 250.0,
        "landing_x_ft": 150.0,
        "landing_y_ft": 200.0,
        "hang_time_s": 2.5,
        "throw_times_s": {"HOME": 5.2},
    }
    result = resolve_baserunning(
        bases,
        BATTER,
        0,
        "SINGLE",
        batted_ball=batted,
        runner_decisions={"second:HOME:2": "ADVANCE"},
    )
    assert result.runs == 0
    assert result.outs_recorded == 1
    assert result.out_runners and result.out_runners[0]["name"] == "Thrown Out"
    assert result.bases["third"] is None
    assert result.bases["first"] == BATTER


def test_sac_fly_tag_up_scores_and_second_runner_advances_on_deep_fly():
    third = _runner(3, "Third", speed=70)
    second = _runner(2, "Second", speed=85)
    bases = {"first": None, "second": second, "third": third}
    batted = {
        "is_clean_hit": False,
        "fielder_id": "CF",
        "fielding_type": "ROUTINE_FLY_CATCH",
        "distance_ft": 320.0,
        "launch_angle_deg": 28.0,
        "landing_x_ft": 0.0,
        "landing_y_ft": 320.0,
        "hang_time_s": 5.0,
        "throw_times_s": {"HOME": 5.5, "3B": 5.0},
    }
    result = resolve_baserunning(bases, BATTER, 0, "IN_PLAY_OUT", batted_ball=batted)
    assert result.runs == 1
    assert result.rbi == 1
    assert result.sac_fly is True
    assert result.outs_recorded == 1
    assert result.bases["third"] == second
    assert result.bases["second"] is None


def test_tag_up_runner_out_at_home_and_shallow_fly_holds():
    third = _runner(3, "Third", speed=70)
    bases = {"first": None, "second": None, "third": third}
    strong_throw = {
        "is_clean_hit": False,
        "fielder_id": "CF",
        "fielding_type": "ROUTINE_FLY_CATCH",
        "distance_ft": 320.0,
        "launch_angle_deg": 28.0,
        "throw_times_s": {"HOME": 3.5},
    }
    out = resolve_baserunning(
        bases,
        BATTER,
        0,
        "IN_PLAY_OUT",
        batted_ball=strong_throw,
        runner_decisions={"third:HOME:3": "TAG_UP"},
    )
    assert out.runs == 0
    assert out.outs_recorded == 2
    assert out.bases["third"] is None
    assert out.out_runners and out.out_runners[0]["name"] == "Third"

    shallow = {
        "is_clean_hit": False,
        "fielder_id": "LF",
        "fielding_type": "ROUTINE_FLY_CATCH",
        "distance_ft": 200.0,
        "launch_angle_deg": 30.0,
        "throw_times_s": {"HOME": 6.0},
    }
    held = resolve_baserunning(bases, BATTER, 0, "IN_PLAY_OUT", batted_ball=shallow)
    assert held.runs == 0
    assert held.bases["third"] == third
    assert held.sac_fly is False

    two_outs = resolve_baserunning(bases, BATTER, 2, "IN_PLAY_OUT", batted_ball=shallow)
    assert two_outs.runs == 0
    assert two_outs.bases["third"] == third


def test_force_out_fielder_choice_and_error_and_double_play():
    first = _runner(1, "First")
    second = _runner(2, "Second")
    third = _runner(3, "Third")
    bases = {"first": first, "second": second, "third": None}

    fc = resolve_baserunning(bases, BATTER, 0, "FIELDERS_CHOICE")
    assert fc.fielders_choice is True
    assert fc.outs_recorded == 1
    assert fc.bases["first"] == BATTER
    assert fc.bases["third"] == second
    assert fc.runs == 0

    dp_bases = {"first": first, "second": None, "third": None}
    dp = resolve_baserunning(dp_bases, BATTER, 0, "DOUBLE_PLAY")
    assert dp.double_play is True
    assert dp.outs_recorded == 2
    assert dp.bases["first"] is None
    assert dp.result_override == "DOUBLE_PLAY"

    error = resolve_baserunning(bases, BATTER, 0, "ERROR", batted_ball={"error_type": "THROW_OFFLINE"})
    assert error.error == "THROW_OFFLINE"
    assert error.outs_recorded == 0
    assert error.bases["first"] == BATTER
    assert error.bases["third"] == second
    assert error.rbi == 0

    loaded = {"first": first, "second": second, "third": third}
    fc_third_out = resolve_baserunning(loaded, BATTER, 2, "FIELDERS_CHOICE")
    assert fc_third_out.outs_recorded == 1
    assert fc_third_out.runs == 0  # third out force suppresses the run


def test_apply_activity_uses_resolver_and_updates_batter_runner_stats():
    r1 = _runner(1, "First")
    r2 = _runner(2, "Second")
    bases = {"first": r1, "second": r2, "third": None}
    tracker = BatterStatsTracker()
    diff = apply_activity(
        _snapshot(bases=bases),
        _activity("DOUBLE"),
        BATTER,
        "Away",
        tracker,
        baserunning_context={"defense": {"arms": {"CF": 60.0}}},
    )
    assert diff.score_delta.get("Away", 0) == 1
    assert diff.outs == 0
    assert diff.advance_batter is True
    assert diff.bases["third"] == r1
    assert diff.bases["second"] == BATTER
    batter_line = tracker.get_line(BATTER)
    assert batter_line["at_bats"] == 1
    assert batter_line["hits"] == 1
    assert batter_line["rbis"] == 1
    assert tracker.get_line(r2)["runs"] == 1

    dp_tracker = BatterStatsTracker()
    dp_diff = apply_activity(
        _snapshot(bases={"first": r1, "second": None, "third": None}, outs=1),
        _activity("DOUBLE_PLAY"),
        BATTER,
        "Away",
        dp_tracker,
        baserunning_context={},
    )
    assert dp_diff.outs == 3
    assert dp_diff.switch_half is True
    line = dp_tracker.get_line(BATTER)
    assert line["at_bats"] == 1
    assert line["hits"] == 0
    assert line["grounded_into_double_play"] == 1


def test_force_play_resolves_double_play_or_fielder_choice_by_runner_speed():
    slow_first = _runner(1, "Slow First", speed=40)
    slow_batter = dict(BATTER, id=11, name="Slow Batter", speed=40)
    batted = {
        "is_clean_hit": False,
        "fielder_id": "SS",
        "fielding_type": "GROUND_SCOOP",
        "launch_angle_deg": 0.0,
        "distance_ft": 80.0,
        "force_play": True,
    }
    dp = resolve_baserunning(
        {"first": slow_first, "second": None, "third": None},
        slow_batter,
        0,
        "IN_PLAY_OUT",
        batted_ball=batted,
    )
    assert dp.double_play is True
    assert dp.outs_recorded == 2
    assert dp.result_override == "DOUBLE_PLAY"
    assert dp.bases["first"] is None

    medium_first = _runner(1, "Medium First", speed=70)
    fast_batter = dict(BATTER, id=12, name="Fast Batter", speed=90)
    fc = resolve_baserunning(
        {"first": medium_first, "second": None, "third": None},
        fast_batter,
        0,
        "IN_PLAY_OUT",
        batted_ball=batted,
    )
    assert fc.fielders_choice is True
    assert fc.outs_recorded == 1
    assert fc.result_override == "FIELDERS_CHOICE"
    assert fc.bases["first"] == fast_batter


def test_double_play_advances_forced_runner_and_scores_loaded_run():
    first = _runner(1, "First")
    second = _runner(2, "Second")
    third = _runner(3, "Third")

    dp_first_second = resolve_baserunning(
        {"first": first, "second": second, "third": None},
        BATTER,
        0,
        "DOUBLE_PLAY",
    )
    assert dp_first_second.outs_recorded == 2
    assert dp_first_second.bases["first"] is None
    assert dp_first_second.bases["third"] == second
    assert dp_first_second.bases["second"] is None
    assert dp_first_second.runs == 0
    assert len(dp_first_second.out_runners) == 2

    dp_loaded = resolve_baserunning(
        {"first": first, "second": second, "third": third},
        BATTER,
        0,
        "DOUBLE_PLAY",
    )
    assert dp_loaded.outs_recorded == 2
    assert dp_loaded.runs == 1
    assert dp_loaded.bases["third"] == second
    assert dp_loaded.run_scorers == [third]

    dp_loaded_two_outs = resolve_baserunning(
        {"first": first, "second": second, "third": third},
        BATTER,
        1,
        "DOUBLE_PLAY",
    )
    assert dp_loaded_two_outs.runs == 0
    assert dp_loaded_two_outs.bases["second"] == second
    assert dp_loaded_two_outs.bases["third"] == third


def test_fielders_choice_third_out_does_not_report_extra_out_runner():
    first = _runner(1, "First")
    second = _runner(2, "Second")
    third = _runner(3, "Third")
    fc = resolve_baserunning(
        {"first": first, "second": second, "third": third},
        BATTER,
        2,
        "FIELDERS_CHOICE",
    )
    assert fc.outs_recorded == 1
    assert [runner["id"] for runner in fc.out_runners] == [first["id"]]
    assert fc.runs == 0
    assert fc.bases["second"] == second
    assert fc.bases["third"] == third
