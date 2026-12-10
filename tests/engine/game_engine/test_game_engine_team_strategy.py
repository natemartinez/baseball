from backend.api.app import create_app
from backend.database.roster_store import roster_store
from backend.engine.game_engine import GameEngine


def test_game_engine_wires_team_strategies_flow_and_active_defense():
    roster_store.warmup()
    home = roster_store.get_roster("NYM", clone=True)
    away = roster_store.get_roster("NYY", clone=True)
    game = GameEngine(home, away, seed=123)

    intent = game.calculate_strategy_and_intent()
    assert "team_adjustments" in intent
    assert intent["team_adjustments"]["team_abbr"] == "NYM"

    payload = game.get_game_state_payload()
    assert "NYM" in payload["team_strategies"] or home["team_name"] in payload["team_strategies"]
    assert "active_defense" in payload
    assert "SS" in payload["active_defense"]["fielders"]


def test_api_teams_and_state_preload_team_strategies():
    app = create_app()
    client = app.test_client()

    teams_res = client.get("/api/teams")
    assert teams_res.status_code == 200
    teams_json = teams_res.get_json()
    assert all("strategy_profile" in t for t in teams_json["teams"])

    state_res = client.get("/api/state")
    assert state_res.status_code == 200
    state_json = state_res.get_json()
    assert "team_strategies" in state_json["game"]
    assert "active_defense" in state_json["game"]

    selection_res = client.get("/api/teams/selection")
    assert selection_res.status_code == 200
    selection_json = selection_res.get_json()
    assert all("strategy_profile" in t for t in selection_json["teams"])


def test_flow_tracker_updates_o1_and_resets_on_half_inning_switch():
    roster_store.warmup()
    home = roster_store.get_roster("NYM", clone=True)
    away = roster_store.get_roster("NYY", clone=True)
    game = GameEngine(home, away, home_name="Home Team", away_name="Away Team", seed=42)

    # Custom team names still resolve strategy from roster metadata
    assert game._defending_team_strategy().team_abbr == "NYM"

    # Score diff sign convention: home leads 3-1 in TOP -> batting trails (-2), defending leads (+2)
    game.score[game.home_name] = 3
    game.score[game.away_name] = 1
    assert game._batting_score_diff() == -2
    assert game._batting_flow_state().score_diff == -2
    assert game._defending_flow_state().score_diff == 2
    assert "TRAILING_AGGRESSION" in game._batting_flow_state().active_triggers

    # Incremental O(1) tracker updates and snapshot triggers
    home_tracker = game._flow_by_team[game.home_name]
    home_tracker.record_pitch("BALL", pitch_category="Fastball")
    home_tracker.record_pitch("BALL", pitch_category="Fastball")
    assert "COMMAND_DRIFT" in game._defending_flow_state().active_triggers

    home_tracker.record_pitch("HOME_RUN", exit_velocity_mph=104.5, pa_ended=True, pitch_category="Fastball")
    home_tracker.record_runs_allowed(2)

    snap = game._defending_flow_state()
    assert snap.consecutive_balls == 0
    assert snap.recent_hard_contact == 1
    assert snap.hard_contact_by_category.get("Fastball") == 1
    assert snap.runs_allowed_this_inning == 2
    assert snap.last_pa_result == "HOME_RUN"

    # Half-inning switch clears per-inning counters while keeping last_pa_result
    game._switch_half_inning()
    assert home_tracker.consecutive_balls == 0
    assert home_tracker.recent_hard_contact == 0
    assert home_tracker.hard_contact_by_category == {}
    assert home_tracker.runs_allowed_this_inning == 0
    assert home_tracker.last_pa_result == "HOME_RUN"


def test_finalize_resolved_pitch_updates_defending_flow_and_handles_third_out():
    roster_store.warmup()
    home = roster_store.get_roster("NYM", clone=True)
    away = roster_store.get_roster("NYY", clone=True)
    game = GameEngine(home, away, seed=99)

    game.outs = 2
    thrown = game.throw_pitch(selection_mode="ai")
    assert thrown["status"] == "success"

    # Resolve with a hard-hit flyball out (>= 95 mph EV) that ends the half-inning
    resolved = game.resolve_pitch(
        contact={
            "contacted": True,
            "exit_velocity_mph": 96.0,
            "launch_angle_deg": 42.0,
            "spray_angle_deg": 0.0,
        }
    )
    assert resolved["status"] == "success"
    assert game.top_bottom == "BOT"
    home_tracker = game._flow_by_team[game.home_name]
    # Because the 3rd out switched half-inning, per-inning hard contact must be reset, not leaked!
    assert home_tracker.recent_hard_contact == 0
    assert home_tracker.last_pa_result == "IN_PLAY_OUT"


def test_api_pitch_throw_and_resolve_accept_manager_override():
    app = create_app()
    client = app.test_client()
    assert client.post("/api/start_game", json={"seed": 77}).status_code == 200

    bad_throw = client.post("/api/pitch/throw", json={"manager_override": "invalid"})
    assert bad_throw.status_code == 400

    throw_res = client.post(
        "/api/pitch/throw",
        json={
            "selection_mode": "ai",
            "manager_override": {"pitch_intent": "STRIKE"},
        },
    )
    assert throw_res.status_code == 200

    resolve_res = client.post(
        "/api/pitch/resolve",
        json={
            "batter_decision": "TAKE",
            "manager_override": {"defense_alignment": "INFIELD_IN"},
        },
    )
    assert resolve_res.status_code == 200
    assert "active_defense" in resolve_res.get_json()["game"]


def test_live_mound_flow_triggers_reach_batting_flow_and_batter_strategy():
    roster_store.warmup()
    home = roster_store.get_roster("NYM", clone=True)
    away = roster_store.get_roster("NYY", clone=True)
    game = GameEngine(home, away, seed=101)

    fastball_strike = {
        "selected_pitch": "4-Seam Fastball",
        "pitch_category": "Fastball",
        "is_strike": True,
        "realized_zone_cat": "HEART",
        "realized_x": 0.0,
        "realized_z": 2.5,
        "velocity_mph": 96.0,
        "target_zone": "heart",
        "nominal_zone": "heart",
    }
    fastball_ball = {
        "selected_pitch": "4-Seam Fastball",
        "pitch_category": "Fastball",
        "is_strike": False,
        "realized_zone_cat": "CHASE",
        "realized_x": 1.4,
        "realized_z": 2.5,
        "velocity_mph": 95.0,
        "target_zone": "chase-away",
        "nominal_zone": "chase-away",
    }

    # Two hard-hit fair fastballs + two consecutive balls in live GameEngine play
    for _ in range(2):
        thrown = game.throw_pitch(delivery=dict(fastball_strike))
        assert thrown["status"] == "success"
        resolved = game.resolve_pitch(
            contact={
                "contacted": True,
                "exit_velocity_mph": 103.0,
                "launch_angle_deg": 18.0,
                "spray_angle_deg": 0.0,
            }
        )
        assert resolved["status"] == "success"
        game.outs = 0  # keep half-inning alive if either ball was caught

    for _ in range(2):
        thrown = game.throw_pitch(delivery=dict(fastball_ball))
        assert thrown["status"] == "success"
        resolved = game.resolve_pitch(batter_decision="TAKE")
        assert resolved["status"] == "success"

    batting_snap = game._batting_flow_state()
    assert "COMMAND_DRIFT" in batting_snap.active_triggers
    assert "HARD_CONTACT_ALERT" in batting_snap.active_triggers
    assert "FASTBALL_HARD_CONTACT" in batting_snap.active_triggers

    next_throw = game.throw_pitch(delivery=dict(fastball_strike))
    assert next_throw["status"] == "success"
    pending_flow = game.orchestrator.pending.flow_state
    assert "COMMAND_DRIFT" in pending_flow.active_triggers
    assert "FASTBALL_HARD_CONTACT" in pending_flow.active_triggers

    next_resolve = game.resolve_pitch()
    assert next_resolve["status"] == "success"
    factors = game.orchestrator._last_context.reaction.decision_factors["factors"]
    assert "team_flow" in factors


def test_invalid_override_batter_approach_on_throw_resolves_cleanly():
    roster_store.warmup()
    home = roster_store.get_roster("NYM", clone=True)
    away = roster_store.get_roster("NYY", clone=True)
    game = GameEngine(home, away, seed=55)

    thrown = game.throw_pitch(
        selection_mode="ai",
        manager_override={"batter_approach": "BUNT"},
    )
    assert thrown["status"] == "success"
    assert game.has_pending_pitch is True

    resolved = game.resolve_pitch(batter_approach="PATIENT")
    assert resolved["status"] == "success"
    assert resolved["phase"] == "RESOLVED"
    assert game.has_pending_pitch is False
    assert game.orchestrator._last_context.reaction.approach == "PATIENT"


def test_two_phase_partial_manager_override_merges_defense_and_approach():
    from backend.engine.game_engine.game_logic.game_flow import ManagerOverrides

    roster_store.warmup()
    home = roster_store.get_roster("NYM", clone=True)
    away = roster_store.get_roster("NYY", clone=True)
    game = GameEngine(home, away, seed=88)

    thrown = game.throw_pitch(
        selection_mode="ai",
        manager_override={"defense_alignment": "INFIELD_IN"},
    )
    assert thrown["status"] == "success"

    captured = {}
    orig_resolve = game.orchestrator.resolve_pitch

    def spy_resolve(*args, **kwargs):
        captured["defense"] = kwargs.get("defense")
        captured["manager_override"] = kwargs.get("manager_override")
        return orig_resolve(*args, **kwargs)

    game.orchestrator.resolve_pitch = spy_resolve

    resolved = game.resolve_pitch(
        manager_override={"batter_approach": "PATIENT"},
    )
    assert resolved["status"] == "success"
    assert captured["defense"].alignment == "INFIELD_IN"
    assert captured["manager_override"] == ManagerOverrides(
        batter_approach="PATIENT",
        defense_alignment="INFIELD_IN",
    )
    assert game.orchestrator._last_context.reaction.approach == "PATIENT"
