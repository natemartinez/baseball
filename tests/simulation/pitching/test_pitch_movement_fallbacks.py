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
