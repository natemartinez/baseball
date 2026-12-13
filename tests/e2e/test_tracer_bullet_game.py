"""
E2E HTTP Tracer Bullet characterization tests.

Exercises the public Flask HTTP API from game startup through 9-inning completion
against the warmed-up mlb.db and real GameEngine (no internal mocking).
"""


MAX_PITCHES = 600


def test_api_startup_and_reset_smoke(e2e_client):
    """Startup, roster, game initialization, and reset endpoints return valid shapes."""
    # Arrange & Act
    health = e2e_client.get("/api/health")
    teams = e2e_client.get("/api/teams")
    team_list = teams.get_json()["teams"]
    roster = e2e_client.get(f"/api/rosters?team_id={team_list[0]['id']}")
    started = e2e_client.post(
        "/api/start_game",
        json={
            "home_team_id": team_list[0]["id"],
            "away_team_id": team_list[1]["id"] if len(team_list) > 1 else team_list[0]["id"],
            "seed": 424201,
        },
    )
    reset = e2e_client.post("/api/reset", json={"seed": 424201})
    state = e2e_client.get("/api/state")

    # Assert
    assert health.status_code == 200
    assert health.get_json()["status"] == "ok"
    assert teams.status_code == 200
    assert len(team_list) >= 2
    assert roster.status_code == 200
    assert roster.get_json()["team_id"] == team_list[0]["id"]
    assert started.status_code == 200
    assert started.get_json()["top_bottom"] == "TOP"
    assert reset.status_code == 200
    assert state.status_code == 200
    state_data = state.get_json()
    assert state_data["game"]
    assert state_data["lineups"]
    assert state_data["rotations"]


def test_full_nine_inning_game_tracer_bullet(e2e_client):
    """A seeded full game completes from /api/start_game to game_over over HTTP."""
    # Arrange
    teams = e2e_client.get("/api/teams").get_json()["teams"]
    home_team_id = teams[0]["id"]
    away_team_id = teams[1]["id"]
    start_resp = e2e_client.post(
        "/api/start_game",
        json={
            "home_team_id": home_team_id,
            "away_team_id": away_team_id,
            "seed": 424201,
        },
    )
    assert start_resp.status_code == 200
    game_state = start_resp.get_json()
    assert game_state["game_over"] is False

    # Act
    api_calls = 0
    while not game_state["game_over"] and api_calls < MAX_PITCHES:
        pitch_resp = e2e_client.post("/api/pitch", json={})
        assert pitch_resp.status_code == 200
        pitch_data = pitch_resp.get_json()

        game_state = pitch_data["game_state"]
        api_calls += 1

    final_state_resp = e2e_client.get("/api/state")
    assert final_state_resp.status_code == 200
    final_game = final_state_resp.get_json()["game"]

    # Assert
    assert game_state["game_over"] is True, (
        f"Game did not finish within {MAX_PITCHES} pitches "
        f"(inning={game_state.get('inning')}, score={game_state.get('score')})"
    )
    assert 200 <= api_calls <= 450, (
        f"Expected 200-450 single-call /api/pitch requests for a 9-inning game, got {api_calls}"
    )
    assert final_game["game_over"] is True
    assert final_game["inning"] >= 9
    home_score = final_game["score"]["home"]
    away_score = final_game["score"]["away"]
    assert isinstance(home_score, int) and home_score >= 0
    assert isinstance(away_score, int) and away_score >= 0
    assert home_score != away_score
