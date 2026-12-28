import pytest
from backend.engine.models.player import Player
from backend.engine.game_engine.fielding_logic import (
    ActiveDefense,
    FielderState,
    STANDARD_FIELDER_COORDINATES,
)


def test_default_active_defense_has_all_8_positions():
    defense = ActiveDefense.default()
    assert len(defense.fielders) == 8
    expected_positions = ('P', '1B', '2B', '3B', 'SS', 'LF', 'CF', 'RF')
    for pos in expected_positions:
        assert pos in defense.fielders
        fielder = defense.fielders[pos]
        assert isinstance(fielder, FielderState)
        assert isinstance(fielder.player, Player)
        assert fielder.position_id == pos
        # Default positioning (65.0) sits exactly at standard coordinates
        std_x, std_y = STANDARD_FIELDER_COORDINATES[pos]
        assert fielder.x == pytest.approx(std_x, abs=0.1)
        assert fielder.y == pytest.approx(std_y, abs=0.1)


def test_active_defense_from_lineup_maps_players():
    rf = Player(name="Aaron Judge", position="RF", ratings={"range": 85.0})
    ss = Player(name="Anthony Volpe", position="SS", ratings={"range": 82.0})
    pitcher = Player(name="Gerrit Cole", position="SP")
    lineup = [rf, ss]

    defense = ActiveDefense.from_lineup(lineup, pitcher)
    assert defense.get_fielder("RF").player.name == "Aaron Judge"
    assert defense.get_fielder("SS").player.name == "Anthony Volpe"
    assert defense.get_fielder("P").player.name == "Gerrit Cole"
    # Unfilled positions populate standard defaults
    cf = defense.get_fielder("CF")
    assert cf is not None
    assert cf.player.position == "CF"


def test_active_defense_to_dict_serializes_player_speed_and_sprint_fps():
    burner = Player(name="Burner", position="CF", ratings={"speed": 95.0})
    anchor = Player(name="Anchor", position="SS", ratings={"speed": 35.0})
    pitcher = Player(name="Pitcher", position="P")
    defense = ActiveDefense.from_lineup([burner, anchor], pitcher)
    payload = defense.to_dict()

    cf = payload["fielders"]["CF"]
    ss = payload["fielders"]["SS"]
    assert cf["speed"] == pytest.approx(95.0, abs=0.1)
    assert ss["speed"] == pytest.approx(35.0, abs=0.1)
    assert cf["sprint_speed_fps"] == pytest.approx(
        defense.get_fielder("CF").sprint_speed_fps, abs=0.01
    )
    assert cf["sprint_speed_fps"] > ss["sprint_speed_fps"]


def test_positioning_rating_applies_depth_shading():
    # CF with 95 positioning shades deeper than default for power protection
    deep_cf = Player(
        name="Deep CF",
        position="CF",
        ratings={"positioning": 95.0, "range": 80.0},
    )
    # CF with 35 positioning plays shallower
    shallow_cf = Player(
        name="Shallow CF",
        position="CF",
        ratings={"positioning": 35.0, "range": 80.0},
    )
    p = Player(name="Pitcher", position="P")

    defense_deep = ActiveDefense.from_lineup([deep_cf], p)
    defense_shallow = ActiveDefense.from_lineup([shallow_cf], p)

    cf_deep_state = defense_deep.get_fielder("CF")
    cf_shallow_state = defense_shallow.get_fielder("CF")

    assert cf_deep_state.y > STANDARD_FIELDER_COORDINATES["CF"][1]
    assert cf_shallow_state.y < STANDARD_FIELDER_COORDINATES["CF"][1]


def test_standard_outfield_coordinates_match_expanded_park():
    assert STANDARD_FIELDER_COORDINATES["LF"] == (-122.0, 268.0)
    assert STANDARD_FIELDER_COORDINATES["CF"] == (0.0, 335.0)
    assert STANDARD_FIELDER_COORDINATES["RF"] == (122.0, 268.0)


def test_standard_corner_infield_coordinates_match_straight_up_alignment():
    import math

    x_1b, y_1b = STANDARD_FIELDER_COORDINATES["1B"]
    off_line_1b = (y_1b - x_1b) / math.sqrt(2.0)
    depth_1b = (y_1b + x_1b) / math.sqrt(2.0) - 90.0
    dist_home_1b = math.hypot(x_1b, y_1b)
    assert 10.0 <= off_line_1b <= 15.0
    assert 0.0 <= depth_1b <= 15.0
    assert 85.0 <= dist_home_1b <= 130.0

    x_3b, y_3b = STANDARD_FIELDER_COORDINATES["3B"]
    off_line_3b = (y_3b - abs(x_3b)) / math.sqrt(2.0)
    depth_3b = (y_3b + abs(x_3b)) / math.sqrt(2.0) - 90.0
    dist_home_3b = math.hypot(x_3b, y_3b)
    assert 10.0 <= off_line_3b <= 15.0
    assert 0.0 <= depth_3b <= 10.0
    assert 80.0 <= dist_home_3b <= 130.0


def test_fielder_state_precomputes_player_kinematics_and_coordinator_queries():
    cf = Player(name="Speed CF", position="CF", ratings={"speed": 90.0, "fielding": 80.0})
    lf = Player(name="Slow LF", position="LF", ratings={"speed": 45.0, "fielding": 70.0})
    defense = ActiveDefense.from_lineup([cf, lf])

    cf_state = defense.get_fielder("CF")
    lf_state = defense.get_fielder("LF")
    ss_state = defense.get_fielder("SS")
    p_state = defense.get_fielder("P")

    assert cf_state.sprint_speed_fps == pytest.approx(cf.get_sprint_speed_fps(), abs=1e-6)
    assert cf_state.reaction_delay_s == pytest.approx(cf.get_reaction_time_s(), abs=1e-6)
    assert cf_state.route_efficiency == pytest.approx(cf.get_route_efficiency(), abs=1e-6)
    assert cf_state.reach_radius_ft == pytest.approx(cf.get_reach_radius_ft(), abs=1e-6)
    assert cf_state.glove_radius_ft == pytest.approx(cf.get_glove_radius_ft(), abs=1e-6)
    assert cf_state.max_vertical_reach_ft == pytest.approx(cf.get_max_vertical_reach_ft(), abs=1e-6)
    assert cf_state.effective_speed == pytest.approx(90.0, abs=1e-6)
    assert cf_state.fielding_rating == pytest.approx(80.0, abs=1e-6)
    assert cf_state.range_rating == pytest.approx(cf.get_defensive_rating("range"), abs=1e-6)
    assert cf_state.reaction_rating == pytest.approx(cf.get_defensive_rating("reaction"), abs=1e-6)
    assert cf_state.route_rating == pytest.approx(cf.get_defensive_rating("route_efficiency"), abs=1e-6)
    assert cf_state.baseball_iq == pytest.approx(cf.get_defensive_rating("baseball_iq"), abs=1e-6)
    assert cf_state.is_infield is False
    assert ss_state.is_infield is True
    assert p_state.is_infield is True

    # Fallback default players remain MLB-average 65.0
    assert ss_state.effective_speed == pytest.approx(65.0, abs=1e-6)
    assert ss_state.fielding_rating == pytest.approx(65.0, abs=1e-6)
    assert p_state.effective_speed == pytest.approx(65.0, abs=1e-6)
    assert p_state.fielding_rating == pytest.approx(65.0, abs=1e-6)

    assert lf_state.can_slide() is True  # range >= 55 even when speed == 45
    # Split-branch coverage for can_slide(): speed >= 45 OR range >= 55
    fast_low_skill_cf = Player(name="Fast Raw CF", position="CF", ratings={"speed": 55.0, "fielding": 35.0})
    fast_low_skill_state = ActiveDefense.from_lineup([fast_low_skill_cf]).get_fielder("CF")
    assert fast_low_skill_state.effective_speed == pytest.approx(55.0, abs=1e-6)
    assert fast_low_skill_state.range_rating == pytest.approx(43.0, abs=1e-6)
    assert fast_low_skill_state.can_slide() is True

    slow_high_skill_lf = Player(name="Slow Instinctive LF", position="LF", ratings={"speed": 40.0, "fielding": 85.0})
    slow_high_skill_state = ActiveDefense.from_lineup([slow_high_skill_lf]).get_fielder("LF")
    assert slow_high_skill_state.effective_speed == pytest.approx(40.0, abs=1e-6)
    assert slow_high_skill_state.range_rating == pytest.approx(67.0, abs=1e-6)
    assert slow_high_skill_state.can_slide() is True

    slow_rf = Player(name="Statue RF", position="RF", ratings={"speed": 40.0, "fielding": 40.0})
    assert ActiveDefense.from_lineup([slow_rf]).get_fielder("RF").can_slide() is False

    assert defense.nearest_fielder_to(110.0, 280.0, outfield_only=True).position_id == "RF"
    assert defense.nearest_fielder_to(-15.0, 320.0, outfield_only=True).position_id == "CF"
    # At -15 deg fence (~ -100, 372), equidistant LF/CF tie breaks to faster CF when by_eta=True
    assert defense.nearest_fielder_to(-99.6, 371.9, outfield_only=True, by_eta=True).position_id == "CF"
    # Slightly closer to LF (by ~2 ft) than CF, yet faster CF still wins by ETA
    assert defense.nearest_fielder_to(-101.0, 371.0, outfield_only=True, by_eta=False).position_id == "LF"
    assert defense.nearest_fielder_to(-101.0, 371.0, outfield_only=True, by_eta=True).position_id == "CF"

    assert cf_state.distance_to(0.0, 335.0) == pytest.approx(0.0, abs=1e-6)
    assert cf_state.estimated_arrival_time(0.0, 335.0) == pytest.approx(cf_state.reaction_delay_s, abs=1e-6)
    assert len(defense.infielders()) == 5
    assert len(defense.outfielders()) == 3


def test_active_defense_to_dict_serializes_full_kinematics_and_catcher():
    lineup = [
        Player(
            name=f"Fast {pos}",
            position=pos,
            ratings={
                "speed": 90.0,
                "fielding": 85.0,
                "reaction": 80.0,
                "route_efficiency": 88.0,
                "arm_strength": 82.0,
                "transfer_speed": 91.0,
            },
        )
        for pos in ("C", "P", "1B", "2B", "3B", "SS", "LF", "CF", "RF")
    ]
    defense = ActiveDefense.from_lineup(lineup)
    assert defense.get_fielder("C") is defense.catcher
    assert defense.catcher is not None
    assert defense.catcher.x == pytest.approx(0.0, abs=0.1)
    assert defense.catcher.y == pytest.approx(-2.5, abs=0.1)

    payload = defense.to_dict()
    assert set(payload["fielders"].keys()) == {"P", "1B", "2B", "3B", "SS", "LF", "CF", "RF"}
    assert "catcher" in payload
    c_dict = payload["catcher"]
    assert c_dict["position_id"] == "C"
    assert c_dict["player_name"] == "Fast C"
    assert c_dict["arm_strength"] == pytest.approx(82.0, abs=0.1)
    assert c_dict["transfer_speed"] == pytest.approx(91.0, abs=0.1)
    for entry in (*payload["fielders"].values(), c_dict):
        for key in (
            "sprint_speed_fps",
            "reaction_delay_s",
            "route_efficiency",
            "fielding",
            "range",
            "reaction",
            "baseball_iq",
            "arm_strength",
            "transfer_speed",
        ):
            assert key in entry and isinstance(entry[key], float)


def test_active_defense_default_and_missing_catcher_synthesize_catcher():
    default_def = ActiveDefense.default()
    assert default_def.catcher is not None
    assert default_def.get_fielder("C") is default_def.catcher
    assert default_def.catcher.position_id == "C"
    assert default_def.catcher.x == pytest.approx(0.0, abs=0.1)
    assert default_def.catcher.y == pytest.approx(-2.5, abs=0.1)

    default_payload = default_def.to_dict()
    assert set(default_payload["fielders"].keys()) == {"P", "1B", "2B", "3B", "SS", "LF", "CF", "RF"}
    assert default_payload["catcher"]["position_id"] == "C"

    no_c_def = ActiveDefense.from_lineup([Player(name="Only SS", position="SS")])
    assert no_c_def.catcher is not None
    assert no_c_def.get_fielder("C") is no_c_def.catcher
    assert no_c_def.to_dict()["catcher"]["player_name"] == "Default C"
