import sys
from pathlib import Path


from backend.engine.game_engine.main import GameEngine


def test_engine_has_no_build_gameday_packet(make_game):
    engine = make_game()
    assert not hasattr(engine, '_build_gameday_packet')


def test_engine_has_no_build_pitch_details(make_game):
    engine = make_game()
    assert not hasattr(engine, '_build_pitch_details')


def test_engine_has_no_advance_runners_helpers(make_game):
    engine = make_game()
    assert not hasattr(engine, '_advance_runners_on_hit')
    assert not hasattr(engine, '_advance_runners_on_walk')


def test_engine_has_commit_method(make_game):
    engine = make_game()
    assert hasattr(engine, '_commit')


def test_engine_has_stats_tracker(make_game):
    engine = make_game()
    assert hasattr(engine, '_stats_tracker')


def test_full_pitch_cycle_resolves(make_game):
    engine = make_game(seed=42)
    result = engine.pitch()
    assert result.get('status') == 'success'
