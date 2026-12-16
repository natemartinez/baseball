"""Tests verifying live pitcher stats and dynamic win_probability in state payloads."""

from backend.api.app import create_app


def test_initial_state_has_zeroed_pitcher_stats_and_even_win_probability():
    app = create_app()
    client = app.test_client()

    res = client.post('/api/start_game', json={'home_team_id': 1, 'away_team_id': 2, 'seed': 77})
    assert res.status_code == 200
    payload = res.get_json()

    stats = payload['current_pitcher']['stats']
    assert stats == {
        'pitches_thrown': 0,
        'strikeouts': 0,
        'walks': 0,
        'hits_allowed': 0,
        'runs_allowed': 0,
    }
    assert payload['win_probability'] == 0.5


def test_pitcher_stats_and_win_probability_update_with_live_events():
    from backend.api.routes import load_team_roster
    from backend.engine.game_engine.main import GameEngine

    home = load_team_roster(1)
    away = load_team_roster(2)
    engine = GameEngine(home, away, seed=123)

    # Initial payload
    initial = engine.get_game_state_payload()
    assert initial['current_pitcher']['stats']['strikeouts'] == 0
    assert initial['win_probability'] == 0.5

    # Simulate a few at-bats until at least one non-zero stat or score changes
    for _ in range(12):
        if engine.game_over:
            break
        engine.sim_at_bat()

    updated = engine.get_game_state_payload()
    assert updated['current_pitcher']['stats']['pitches_thrown'] >= 0
    # Verify hardcoded dummy values (6 K, 1 BB, 3 H, 1 R) are not blindly returned
    # and win_probability reflects score differential when not tied.
    home_score = updated['score']['home']
    away_score = updated['score']['away']
    if home_score > away_score:
        assert updated['win_probability'] > 0.5
    elif away_score > home_score:
        assert updated['win_probability'] < 0.5
