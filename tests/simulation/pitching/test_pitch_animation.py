import math
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from backend.engine.game_engine.orchestration.packet_builder import (  # noqa: E402
    build_pitch_details,
)
from backend.engine.game_engine.serialization.arsenal_payload import (  # noqa: E402
    DEFAULT_ARSENAL_PAYLOAD,
    build_arsenal_payload,
)
from backend.engine.pitching_engine.pitcher_info.pitch_animation import (  # noqa: E402
    derive_pitch_animation,
    normalize_pitch_animation,
)
from backend.engine.pitching_engine.pitcher_info.pitch_objects import (  # noqa: E402
    Pitch,
    PitchArsenal,
)


def test_explicit_animation_override_wins_and_normalizes():
    source = {
        'spin_axis_deg': 210.0,
        'spin_rpm': 2400,
        'animation': {
            'spin_axis_deg': 390.0,
            'spin_rate_rpm': 3000,
            'spin_axis': [9, 9, 9],
        },
    }
    animation = derive_pitch_animation(source)
    assert animation['spin_axis_deg'] == 30.0
    assert animation['spin_rate_rpm'] == 3000.0
    assert math.isclose(animation['spin_axis'][0], math.sqrt(3) / 2, abs_tol=1e-5)
    assert math.isclose(animation['spin_axis'][1], 0.5, abs_tol=1e-5)
    assert animation['spin_axis'][2] == 0.0
    assert math.isclose(
        animation['angular_velocity_rad_s'],
        3000.0 * 2.0 * math.pi / 60.0,
        abs_tol=1e-4,
    )


def test_derives_axis_from_break_when_axis_missing():
    animation = derive_pitch_animation(
        {
            'category': 'FASTBALL',
            'spin_rpm': 2500,
            'horizontal_break_in': -7.5,
            'induced_vertical_break_in': 16.0,
        }
    )
    expected = (math.degrees(math.atan2(16.0, -7.5)) + 90.0) % 360.0
    assert math.isclose(animation['spin_axis_deg'], round(expected, 4), abs_tol=1e-3)
    assert animation['spin_rate_rpm'] == 2500.0


def test_missing_axis_and_break_use_category_defaults():
    assert derive_pitch_animation({'category': 'FASTBALL'})['spin_axis_deg'] == 180.0
    assert derive_pitch_animation({'category': 'BREAKING'})['spin_axis_deg'] == 0.0
    assert derive_pitch_animation({'category': 'OFF_SPEED'})['spin_axis_deg'] == 180.0
    assert derive_pitch_animation({})['spin_axis_deg'] == 180.0
    assert derive_pitch_animation({'category': 'BREAKING'})['spin_rate_rpm'] == 2400.0


def test_normalize_animation_uses_fallback_fields_for_partial_override():
    animation = normalize_pitch_animation(
        {'spin_axis_deg': 330.0},
        {
            'category': 'BREAKING',
            'spin_rpm': 1800,
            'spin_axis_deg': 30.0,
        },
    )
    assert animation['spin_axis_deg'] == 330.0
    assert animation['spin_rate_rpm'] == 1800.0


def test_opposite_axes_for_four_seam_and_curve():
    four_seam = derive_pitch_animation(
        {'spin_axis_deg': 210.0, 'spin_rpm': 2480, 'category': 'FASTBALL'}
    )
    curve = derive_pitch_animation(
        {'spin_axis_deg': 30.0, 'spin_rpm': 2840, 'category': 'BREAKING'}
    )
    assert four_seam['spin_axis_deg'] == 210.0
    assert curve['spin_axis_deg'] == 30.0
    assert math.isclose(
        four_seam['spin_axis'][0] + curve['spin_axis'][0], 0.0, abs_tol=1e-6
    )
    assert math.isclose(
        four_seam['spin_axis'][1] + curve['spin_axis'][1], 0.0, abs_tol=1e-6
    )


def test_pitch_object_and_raw_list_include_animation():
    pitch = Pitch.from_dict(
        {
            'name': 'Slider',
            'category': 'BREAKING',
            'velocity_mph': 86,
            'spin_rate_rpm': 2600,
            'spin_axis_deg': 110.0,
            'horizontal_break_in': 7.0,
            'induced_vertical_break_in': 2.0,
        }
    )
    assert pitch.spin_axis_deg == 110.0
    assert pitch.animation['spin_axis_deg'] == 110.0
    assert pitch.animation['spin_rate_rpm'] == 2600.0
    arsenal = PitchArsenal(
        [
            {
                'name': 'Slider',
                'category': 'BREAKING',
                'velocity_mph': 86,
                'spin_rate_rpm': 2600,
                'spin_axis_deg': 110.0,
            }
        ]
    )
    raw = arsenal.to_raw_list()
    assert raw[0]['spin_axis_deg'] == 110.0
    assert raw[0]['animation']['spin_axis_deg'] == 110.0


def test_pitch_derives_axis_from_break_when_axis_missing():
    expected = round((math.degrees(math.atan2(16.0, -7.5)) + 90.0) % 360.0, 4)
    pitch = Pitch.from_dict(
        {
            'name': 'Running Fastball',
            'category': 'FASTBALL',
            'velocity_mph': 94,
            'spin_rate_rpm': 2500,
            'horizontal_break_in': -7.5,
            'induced_vertical_break_in': 16.0,
        }
    )
    assert math.isclose(pitch.spin_axis_deg, expected, abs_tol=1e-3)
    assert math.isclose(pitch.animation['spin_axis_deg'], expected, abs_tol=1e-3)
    direct = Pitch(
        name='Running Fastball 2',
        category='FASTBALL',
        velocity_mph=94,
        spin_rpm=2500,
        horizontal_break_in=-7.5,
        induced_vertical_break_in=16.0,
    )
    assert math.isclose(direct.spin_axis_deg, expected, abs_tol=1e-3)
    assert math.isclose(direct.animation['spin_axis_deg'], expected, abs_tol=1e-3)


def test_arsenal_payload_defaults_and_hydrated_items_include_animation():
    for item in DEFAULT_ARSENAL_PAYLOAD:
        assert 'animation' in item
        assert 'spin_axis' in item['animation']
        assert item['animation']['spin_rate_rpm'] == item['spin_rpm']

    pitcher = SimpleNamespace(
        pitch_arsenal=[
            {
                'name': 'Slider',
                'category': 'BREAKING',
                'velocity_mph': 85,
                'spin_rate_rpm': 2650,
                'spin_axis_deg': 110.0,
                'horizontal_break_in': 7.0,
                'induced_vertical_break_in': 2.0,
            }
        ]
    )
    payload = build_arsenal_payload(pitcher, active_state=None)
    assert len(payload) == 1
    assert payload[0]['spin_rpm'] == 2650
    assert payload[0]['animation']['spin_axis_deg'] == 110.0
    assert payload[0]['animation']['spin_rate_rpm'] == 2650.0


def test_pitch_details_include_animation():
    context = SimpleNamespace(
        delivery={
            'selected_pitch': 'Spike Curveball',
            'pitch_category': 'BREAKING',
            'velocity_mph': 81.0,
            'spin_rpm': 2840,
            'spin_axis_deg': 30.0,
        },
        actual_zone_name='ZONE_5',
        inputs=None,
        gameday_packet={},
    )
    details = build_pitch_details(context, 'Called strike')
    assert details['spin_axis_deg'] == 30.0
    assert details['animation']['spin_axis_deg'] == 30.0
    assert details['animation']['spin_rate_rpm'] == 2840.0
