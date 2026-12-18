from backend.api.app import create_app
from backend.api.routes import load_team_roster
from backend.engine.game_engine.main import GameEngine


def test_state_payload_lineups_are_one_through_nine():
    app = create_app()
    client = app.test_client()
    state = client.get('/api/state').get_json()

    assert len(state['lineups']) == 2
    for team_lineup in state['lineups']:
        assert len(team_lineup['lineup']) == 9
        assert [
            entry['batting_order'] for entry in team_lineup['lineup']
        ] == list(range(1, 10))


def test_batting_order_cycles_after_nine_batters():
    home = load_team_roster(1)
    away = load_team_roster(2)
    engine = GameEngine(home, away, seed=7)

    assert len(engine.away_lineup) == 9
    assert len(engine.home_lineup) == 9

    first_name = engine.current_batter_obj().name
    for _ in range(9):
        engine._advance_batter_order()

    assert engine.away_batter_idx == 0
    assert engine.current_batter_obj().name == first_name

    engine._advance_batter_order()
    assert engine.away_batter_idx == 1
    assert engine.current_batter_obj().name == engine.away_lineup[1].name
