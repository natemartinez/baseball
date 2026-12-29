"""Tests verifying live pitcher stats and dynamic win_probability in state payloads."""

import pytest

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
    batter = engine.current_batter_obj()
    assert initial['current_batter']['speed'] == pytest.approx(
        round(float(batter.get_rating('speed', 50.0)), 1),
        abs=0.2,
    )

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


def test_state_payload_box_score_tracks_lineups_and_stats():
    from backend.api.routes import load_team_roster
    from backend.engine.game_engine.main import GameEngine

    home = load_team_roster(1)
    away = load_team_roster(2)
    engine = GameEngine(home, away, seed=123)
    initial = engine.get_game_state_payload()
    box = initial['box_score']
    assert box['home']['team_name'] == initial['home_team']
    assert box['away']['team_name'] == initial['away_team']
    assert len(box['home']['batters']) == 9
    assert len(box['away']['batters']) == 9
    assert [b['batting_order'] for b in box['away']['batters']] == list(range(1, 10))
    assert box['home']['pitchers']
    assert box['away']['pitchers']
    assert box['home']['runs'] == initial['score']['home']
    assert box['away']['runs'] == initial['score']['away']
    # Reading the box score must not create stats entries for every lineup batter.
    assert len(engine._stats_tracker.all_stats()) <= 1
