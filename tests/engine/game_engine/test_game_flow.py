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
