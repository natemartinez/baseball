from backend.engine.game_engine.game_logic.game_flow import (
    FLOW_TRIGGER_EFFECTS,
    GameFlowState,
    ManagerOverrides,
    TeamFlowTracker,
)


def test_team_flow_tracker_activates_triggers_in_o1_and_resets_on_half_inning():
    tracker = TeamFlowTracker()
    tracker.record_pitch(pitch_result="BALL", exit_velocity_mph=None, pa_ended=False, pitch_category="Fastball")
    tracker.record_pitch(pitch_result="BALL", exit_velocity_mph=None, pa_ended=False, pitch_category="Fastball")
    tracker.record_pitch(pitch_result="DOUBLE", exit_velocity_mph=104.2, pa_ended=True, pitch_category="Fastball")
    tracker.record_pitch(pitch_result="SINGLE", exit_velocity_mph=99.1, pa_ended=True, pitch_category="Fastball")
    tracker.record_runs_allowed(2)

    snap = tracker.snapshot(score_diff=-1, inning=8, outs=1)
    assert isinstance(snap, GameFlowState)
    assert snap.hard_contact_by_category.get("Fastball") == 2
    assert "HARD_CONTACT_ALERT" in snap.active_triggers
    assert "FASTBALL_HARD_CONTACT" in snap.active_triggers
    assert "LATE_CLOSE_DEFENSE" in snap.active_triggers
    assert snap.last_pa_result == "SINGLE"

    tracker.reset_inning()
    after_reset = tracker.snapshot(score_diff=-1, inning=9, outs=0)
    assert after_reset.consecutive_balls == 0
    assert after_reset.runs_allowed_this_inning == 0
    assert after_reset.hard_contact_by_category == {}
    assert "HARD_CONTACT_ALERT" not in after_reset.active_triggers
    assert "FASTBALL_HARD_CONTACT" not in after_reset.active_triggers


def test_command_drift_trigger_fires_on_consecutive_balls_and_clears_on_strike():
    tracker = TeamFlowTracker()
    tracker.record_pitch(pitch_result="BALL", exit_velocity_mph=None, pa_ended=False)
    tracker.record_pitch(pitch_result="BALL", exit_velocity_mph=None, pa_ended=False)
    assert "COMMAND_DRIFT" in tracker.snapshot(score_diff=0, inning=3, outs=0).active_triggers

    tracker.record_pitch(pitch_result="CALLED_STRIKE", exit_velocity_mph=None, pa_ended=False)
    assert "COMMAND_DRIFT" not in tracker.snapshot(score_diff=0, inning=3, outs=0).active_triggers
    assert "COMMAND_DRIFT" in FLOW_TRIGGER_EFFECTS
    assert "FASTBALL_HARD_CONTACT" in FLOW_TRIGGER_EFFECTS
    assert ManagerOverrides(defense_alignment="INFIELD_IN").defense_alignment == "INFIELD_IN"


def test_snapshot_copies_category_dict_and_supports_walk_pressure_and_reexports():
    from backend.engine.game_engine import game_logic

    assert game_logic.GameFlowState is GameFlowState
    assert game_logic.ManagerOverrides is ManagerOverrides
    assert game_logic.TeamFlowTracker is TeamFlowTracker
    assert game_logic.FLOW_TRIGGER_EFFECTS is FLOW_TRIGGER_EFFECTS

    expected_triggers = {
        "COMMAND_DRIFT",
        "HARD_CONTACT_ALERT",
        "FASTBALL_HARD_CONTACT",
        "LATE_CLOSE_DEFENSE",
        "TRAILING_AGGRESSION",
        "WALK_PRESSURE",
    }
    assert expected_triggers.issubset(FLOW_TRIGGER_EFFECTS.keys())

    tracker = TeamFlowTracker()
    tracker.record_pitch(
        pitch_result="DOUBLE",
        exit_velocity_mph=101.0,
        pa_ended=True,
        pitch_category="FASTBALL",
    )
    first_snap = tracker.snapshot(score_diff=-2, inning=5, outs=1)
    assert first_snap.hard_contact_by_category == {"Fastball": 1}
    assert "TRAILING_AGGRESSION" in first_snap.active_triggers

    tracker.record_pitch(pitch_result="BALL", exit_velocity_mph=None, pa_ended=True)
    tracker.record_pitch(pitch_result="WALK", exit_velocity_mph=None, pa_ended=True)
    tracker.record_pitch(
        pitch_result="SINGLE",
        exit_velocity_mph=98.5,
        pa_ended=True,
        pitch_category="Fastball",
    )
    second_snap = tracker.snapshot(score_diff=-2, inning=5, outs=2)

    assert first_snap.hard_contact_by_category == {"Fastball": 1}
    assert second_snap.hard_contact_by_category == {"Fastball": 2}
    assert "WALK_PRESSURE" in second_snap.active_triggers
    assert "FASTBALL_HARD_CONTACT" in second_snap.active_triggers

    minimal_flow = GameFlowState(
        score_diff=0,
        inning=5,
        outs=1,
        is_late_close=False,
        consecutive_balls=2,
        recent_hard_contact=0,
        runs_allowed_this_inning=0,
        last_pa_result=None,
        active_triggers=("COMMAND_DRIFT",),
    )
    assert minimal_flow.hard_contact_by_category == {}
    assert ManagerOverrides.from_dict({"pitch_intent": "STRIKE"}).pitch_intent == "STRIKE"


def test_foul_balls_do_not_count_toward_hard_contact_triggers():
    tracker = TeamFlowTracker()
    tracker.record_pitch(
        pitch_result="FOUL",
        exit_velocity_mph=103.5,
        pa_ended=False,
        pitch_category="Fastball",
    )
    tracker.record_pitch(
        pitch_result="FOUL",
        exit_velocity_mph=99.0,
        pa_ended=False,
        pitch_category="Fastball",
    )

    snap = tracker.snapshot(score_diff=0, inning=4, outs=1)
    assert snap.recent_hard_contact == 0
    assert snap.hard_contact_by_category == {}
    assert "HARD_CONTACT_ALERT" not in snap.active_triggers
    assert "FASTBALL_HARD_CONTACT" not in snap.active_triggers


def test_manager_overrides_merge_preserves_partial_fields():
    base = ManagerOverrides(pitch_intent="STRIKE", defense_alignment="INFIELD_IN")
    merged = ManagerOverrides.merge(base, {"batter_approach": "PATIENT"})
    assert merged == ManagerOverrides(
        pitch_intent="STRIKE",
        batter_approach="PATIENT",
        defense_alignment="INFIELD_IN",
    )
    assert ManagerOverrides.merge(None, None) is None
