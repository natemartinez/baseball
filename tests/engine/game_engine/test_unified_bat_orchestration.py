import random
from backend.engine.game_engine.orchestration.pitch_orchestrator import PitchFlowOrchestrator, PitchPhase
from tests.conftest import _game
from tests.engine.game_engine.test_orchestrator import DeferredController


def test_stage1_emits_bat_spec_and_cpu_swing_plan_without_spoiling_result():
    game = _game(seed=2026, batter_id=4)
    thrown = game.throw_pitch(pitch_intent="STRIKE", target_zone="heart")
    assert thrown["status"] == "success"
    assert "bat_spec" in thrown and thrown["bat_spec"]["batter_side"] in ("L", "R")
    assert "cpu_swing_plan" in thrown and thrown["cpu_swing_plan"] is not None
    assert "should_swing" in thrown["cpu_swing_plan"]
    assert thrown["gameday_packet"]["result"]["call"] is None

    resolved = game.resolve_pitch()
    assert resolved["status"] == "success"
    expected_decision = "SWING" if thrown["cpu_swing_plan"]["should_swing"] else "TAKE"
    assert resolved["pitch_details"]["batter_decision"] == expected_decision


def test_stage2_accepts_human_swing_input_and_respects_ratings():
    game = _game(seed=2026, batter_id=4)
    thrown = game.throw_pitch(pitch_intent="STRIKE", target_zone="heart", practice=True)
    rx = thrown["execution"]["realized_x"]
    rz = thrown["execution"]["realized_z"]
    resolved = game.resolve_pitch(
        batter_decision="SWING",
        swing_input={"aim_x": rx, "aim_y": rz, "timing_offset_ms": 0.0, "charge": 0.8},
    )
    assert resolved["status"] == "success"
    assert resolved["pitch_details"]["batter_decision"] == "SWING"
    assert resolved["pitch_details"]["exit_velocity_mph"] is not None


def test_deferred_controller_skips_stage1_plan_and_pauses_at_awaiting_reaction():
    game = _game(seed=2026, batter_id=4)
    game.orchestrator = PitchFlowOrchestrator(rng=game.rng, batter_controller=DeferredController())
    thrown = game.throw_pitch(pitch_intent="STRIKE", target_zone="heart")
    assert thrown["cpu_swing_plan"] is None
    paused = game.resolve_pitch()
    assert paused["phase"] == PitchPhase.AWAITING_REACTION.value
    resumed = game.submit_batter_reaction("SWING")
    assert resumed["pitch_details"]["batter_decision"] == "SWING"


def test_practice_mode_omits_cpu_plan_and_accepts_swing_input():
    game = _game(seed=2026, batter_id=4)
    game.set_mode("PRACTICE")
    thrown = game.mode_controller.throw_pitch(
        pitch_name="4-Seam Fastball",
        target_zone="heart",
        custom_target={"x": 0.0, "z": 2.5},
    )
    assert thrown["cpu_swing_plan"] is None
    assert thrown["bat_spec"] is not None
    rx = thrown["execution"]["realized_x"]
    rz = thrown["execution"]["realized_z"]
    resolved = game.mode_controller.resolve_pitch(
        batter_decision="SWING",
        swing_input={"aim_x": rx, "aim_y": rz, "timing_offset_ms": 0.0, "charge": 0.75},
    )
    assert resolved["pitch_details"]["batter_decision"] == "SWING"
    assert resolved["pitch_details"]["exit_velocity_mph"] is not None


def test_stage2_bare_swing_and_override_mismatch_and_sim_at_bat_determinism():
    # Bare SWING in practice mode (cpu_swing_input is None -> synthesizes via CpuSwingPlanner)
    game_p = _game(seed=2026, batter_id=4)
    game_p.throw_pitch(pitch_intent="STRIKE", target_zone="heart", practice=True)
    resolved_p = game_p.resolve_pitch(batter_decision="SWING")
    assert resolved_p["status"] == "success"
    assert resolved_p["pitch_details"]["batter_decision"] == "SWING"

    # Stage 2 override mismatch re-evaluates AIBatterController
    game_o = _game(seed=2026, batter_id=4)
    game_o.throw_pitch(pitch_intent="STRIKE", target_zone="heart")
    resolved_o = game_o.resolve_pitch(batter_approach="AGGRESSIVE")
    assert resolved_o["status"] == "success"

    # sim_at_bat() determinism for identical seeds
    g1 = _game(seed=999, batter_id=4)
    g2 = _game(seed=999, batter_id=4)
    r1 = g1.sim_at_bat()
    r2 = g2.sim_at_bat()
    assert r1["gameday_packet"]["result"] == r2["gameday_packet"]["result"]
    assert r1["pitch_details"]["batter_decision"] == r2["pitch_details"]["batter_decision"]

