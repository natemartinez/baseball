from backend.engine.pitching_engine.pitcher_info.pitch_objects import movement_for


def test_movement_for_fallback_is_distinct_per_pitch_type():
    names = [
        'Four-Seam Fastball',
        'Power Sinker',
        'Cutter',
        'Slider',
        'Spin Monster Sweeper',
        'Spike Curveball',
        'Knuckle Curve',
        'Changeup',
        'Circle Change',
        'Splitter',
        'Ghost Fork',
        'Slurve',
        'Screwball',
    ]
    movements = {name: movement_for(name) for name in names}
    signatures = [(m['hb'], m['ivb']) for m in movements.values()]
    assert len(set(signatures)) == len(names), movements


def test_four_seam_spelling_aliases_share_movement():
    assert movement_for('4-Seam Fastball') == movement_for('Four-Seam Fastball')


def test_slider_and_sweeper_fallbacks_are_in_realistic_ranges():
    sweeper = movement_for('Sweeper')
    slider = movement_for('Slider')
    assert 10.0 <= sweeper['hb'] <= 18.0
    assert 0.0 <= sweeper['ivb'] <= 4.0
    assert 2.0 <= slider['hb'] <= 7.0
    assert -3.0 <= slider['ivb'] <= 2.0
