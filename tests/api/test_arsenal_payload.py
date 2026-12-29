import sys
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from backend.engine.game_engine.serialization.arsenal_payload import (
    build_arsenal_payload,
    DEFAULT_ARSENAL_PAYLOAD,
)


def test_none_pitcher_returns_default():
    result = build_arsenal_payload(None, None)
    assert result == [dict(item) for item in DEFAULT_ARSENAL_PAYLOAD]


def test_pitcher_with_no_arsenal_returns_default():
    p = MagicMock()
    p.pitch_arsenal = []
    result = build_arsenal_payload(p, None)
    assert result == [dict(item) for item in DEFAULT_ARSENAL_PAYLOAD]


def test_returns_list_of_dicts():
    result = build_arsenal_payload(None, None)
    assert isinstance(result, list)
    assert all(isinstance(item, dict) for item in result)


def test_default_arsenal_payload_sigma_scaled_to_radius():
    """Validates that DEFAULT_ARSENAL_PAYLOAD and DEFAULT_ARSENAL sigmas match max_radius_inches / 30.0."""
    from backend.engine.pitching_engine.pitcher_info.pitch_objects import DEFAULT_ARSENAL

    for source, label in [
        (DEFAULT_ARSENAL_PAYLOAD, "DEFAULT_ARSENAL_PAYLOAD"),
        (DEFAULT_ARSENAL, "DEFAULT_ARSENAL"),
    ]:
        for pitch in source:
            radius = pitch["max_radius_inches"]
            expected_sigma = round(radius / 30.0, 3)
            actual_sigma = round(pitch["sigma"], 3)
            assert actual_sigma == expected_sigma, (
                f"{label} {pitch.get('name') or pitch.get('id')} has unscaled sigma: "
                f"radius={radius}, sigma={actual_sigma}, expected={expected_sigma}"
            )


def test_default_sweeper_profile_is_inside_realistic_ranges_and_in_sync():
    from backend.engine.pitching_engine.pitcher_info.pitch_objects import DEFAULT_ARSENAL

    sweepers = []
    for source, label in [
        (DEFAULT_ARSENAL_PAYLOAD, "DEFAULT_ARSENAL_PAYLOAD"),
        (DEFAULT_ARSENAL, "DEFAULT_ARSENAL"),
    ]:
        sweeper = next(item for item in source if item["name"] == "Spin Monster Sweeper")
        assert 80.0 <= sweeper["velocity_mph"] <= 84.0, label
        assert 80.0 <= sweeper["velocity_min_mph"] <= sweeper["velocity_mph"], label
        assert sweeper["velocity_mph"] <= sweeper["velocity_max_mph"] <= 84.0, label
        assert 10.0 <= sweeper["horizontal_break_in"] <= 18.0, label
        assert 0.0 <= sweeper["induced_vertical_break_in"] <= 4.0, label
        sweepers.append(
            (
                sweeper["velocity_mph"],
                sweeper["velocity_min_mph"],
                sweeper["velocity_max_mph"],
                sweeper["velocity_display"],
                sweeper["horizontal_break_in"],
                sweeper["induced_vertical_break_in"],
            )
        )
    assert sweepers[0] == sweepers[1]


def test_hydrated_pitch_object_includes_dynamic_menu_badge():
    p = MagicMock()
    p.pitch_arsenal = [
        {
            "name": "4-Seam Fastball",
            "velocity_mph": 98.0,
            "spin_rpm": 2500,
            "break_rating": 88,
            "control_rating": 91,
            "statcast": {"stuff_plus": 128},
        },
        {
            "name": "Slider",
            "velocity_mph": 85.0,
            "spin_rpm": 2650,
            "break_rating": 82,
            "control_rating": 72,
            "statcast": {"stuff_plus": 109},
        },
    ]
    result = build_arsenal_payload(p, None)
    assert len(result) == 2
    for pitch in result:
        assert "menu_badge" in pitch
        assert isinstance(pitch["menu_badge"], dict)
        assert pitch["menu_badge"]["label"]
        assert pitch["menu_badge"]["value"]
    assert result[0]["menu_badge"] != result[1]["menu_badge"]




