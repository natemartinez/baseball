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
