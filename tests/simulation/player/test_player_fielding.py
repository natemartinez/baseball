import pytest
from backend.engine.models.player import (
    Player,
    DEFAULT_DEFENSIVE_RATINGS,
    DEFENSIVE_RATING_KEYS,
    POSITION_WEIGHTS,
    POSITION_GATES,
)


def test_defensive_keys_defined():
    expected_keys = {
        "reaction",
        "route_efficiency",
        "range",
        "fielding",
        "transfer_speed",
        "arm_strength",
        "arm_accuracy",
        "body_control",
        "positioning",
        "baseball_iq",
    }
    assert set(DEFENSIVE_RATING_KEYS) == expected_keys
    for k in expected_keys:
        assert k in DEFAULT_DEFENSIVE_RATINGS
        assert DEFAULT_DEFENSIVE_RATINGS[k] == 65.0


def test_get_defensive_rating_fallback():
    p = Player(name="Bare Player")
    assert p.get_defensive_rating("arm_strength") == 65.0
    assert p.get_defensive_rating("range") == 50.0
    assert p.get_defensive_rating("reaction") == 50.0
    assert p.get_defensive_rating("fielding") == 50.0


def test_get_defensive_rating_explicit():
    p = Player(name="Speedster", ratings={"range": 95.0, "reaction": 82.0})
    assert p.get_defensive_rating("range") == 95.0
    assert p.get_defensive_rating("reaction") == 82.0
    assert p.get_defensive_rating("arm_strength") == 65.0


def test_kinematic_conversion_helpers():
    # Elite defender (all 99 + speed 99)
    elite = Player(name="Elite", ratings={**{k: 99.0 for k in DEFENSIVE_RATING_KEYS}, "speed": 99.0})
    assert elite.get_reaction_time_s() == pytest.approx(0.45 - (99.0 / 100.0) * 0.27, abs=1e-3)
    assert elite.get_sprint_speed_fps() == pytest.approx(23.0 + (99.0 / 100.0) * 7.5, abs=1e-3)
    assert elite.get_route_efficiency() == pytest.approx(0.86 + (99.0 / 100.0) * 0.135, abs=1e-3)
    assert elite.get_reach_radius_ft() == pytest.approx(5.5 + (99.0 / 100.0) * 4.5, abs=1e-3)
    assert elite.get_glove_radius_ft() == pytest.approx(3.2 + (99.0 / 100.0) * 2.3, abs=1e-3)
    assert elite.get_transfer_time_s() == pytest.approx(0.85 - (99.0 / 100.0) * 0.40, abs=1e-3)
    assert elite.get_throw_speed_mph() == pytest.approx(70.0 + (99.0 / 100.0) * 32.0, abs=1e-3)

    # Poor defender (all 0 + speed 0)
    poor = Player(name="Poor", ratings={**{k: 0.0 for k in DEFENSIVE_RATING_KEYS}, "speed": 0.0})
    assert poor.get_reaction_time_s() == pytest.approx(0.45, abs=1e-3)
    assert poor.get_sprint_speed_fps() == pytest.approx(23.0, abs=1e-3)
    assert poor.get_route_efficiency() == pytest.approx(0.86, abs=1e-3)
    assert poor.get_reach_radius_ft() == pytest.approx(5.5, abs=1e-3)
    assert poor.get_glove_radius_ft() == pytest.approx(3.2, abs=1e-3)
    assert poor.get_transfer_time_s() == pytest.approx(0.85, abs=1e-3)
    assert poor.get_throw_speed_mph() == pytest.approx(70.0, abs=1e-3)


def test_speed_and_fielding_separation_and_roster_hydration():
    burner = Player(name="Burner", position="CF", ratings={"speed": 92.0, "fielding": 45.0})
    crafty = Player(name="Crafty", position="LF", ratings={"speed": 35.0, "fielding": 82.0})
    assert burner.get_sprint_speed_fps() == pytest.approx(23.0 + 7.5 * 0.92, abs=1e-3)
    assert crafty.get_sprint_speed_fps() == pytest.approx(23.0 + 7.5 * 0.35, abs=1e-3)
    assert crafty.get_reaction_time_s() < burner.get_reaction_time_s()
    assert crafty.get_route_efficiency() > burner.get_route_efficiency()

    # Explicit speed + explicit range must not double-count or overwrite speed
    hybrid = Player(name="Hybrid", position="RF", ratings={"speed": 50.0, "range": 85.0, "fielding": 70.0})
    assert hybrid.get_sprint_speed_fps() == pytest.approx(23.0 + 7.5 * 0.50, abs=1e-3)
    assert hybrid.get_reach_radius_ft() == pytest.approx(5.5 + 4.5 * 0.85, abs=1e-3)

    # Legacy fallback: range only (no speed) falls back effective_speed -> range
    legacy = Player(name="Legacy", position="CF", ratings={"range": 95.0})
    assert legacy.get_sprint_speed_fps() == pytest.approx(23.0 + 7.5 * 0.95, abs=1e-3)

    # Pitchers get neutral cached kinematics so FielderState reads uniformly
    pitcher = Player(name="Ace", position="SP")
    assert pitcher.get_sprint_speed_fps() == pytest.approx(23.0 + 7.5 * 0.50, abs=1e-3)
    assert pitcher.get_reach_radius_ft() == pytest.approx(5.5 + 4.5 * 0.50, abs=1e-3)

    # Verify RosterStore real players get distinct sprint speeds & unmasked sub-ratings
    from backend.database.roster_store import RosterStore

    store = RosterStore()
    store.warmup(force=True)
    players_by_name = {}
    for team in store.get_all_teams():
        roster = store.get_roster(team["id"])
        for p in roster.get("position_players", []):
            players_by_name[p.name] = p

    lindor = players_by_name["Francisco Lindor"]
    stanton = players_by_name["Giancarlo Stanton"]
    assert lindor.get_sprint_speed_fps() == pytest.approx(23.0 + 7.5 * 0.85, abs=1e-3)
    assert stanton.get_sprint_speed_fps() == pytest.approx(23.0 + 7.5 * 0.50, abs=1e-3)
    assert lindor.get_sprint_speed_fps() > stanton.get_sprint_speed_fps()
    assert lindor.get_reaction_time_s() < stanton.get_reaction_time_s()

    # Bench/depth position players (batting_order >= 10) from the full 2026
    # seed must retain their seeded speed/defensive ratings rather than being
    # masked by fallback defaults.
    bench_players = [
        p for p in players_by_name.values()
        if (getattr(p, "batting_order", None) or 0) >= 10
    ]
    assert bench_players
    for bench_player in bench_players:
        speed_rating = bench_player.ratings.get("speed")
        assert speed_rating is not None
        assert bench_player.get_sprint_speed_fps() == pytest.approx(
            23.0 + 7.5 * (float(speed_rating) / 100.0), abs=1e-3
        )
        assert bench_player.get_defensive_rating("range") == pytest.approx(
            float(bench_player.ratings.get("range")), abs=1e-3
        )


def test_player_explicit_none_defensive_ratings_backfilled():
    null_range = Player(name="Null Range", ratings={"range": None, "speed": 80.0, "fielding": 60.0})
    assert null_range.get_rating("range") == pytest.approx(68.0, abs=1e-3)
    assert null_range.get_defensive_rating("range") == pytest.approx(68.0, abs=1e-3)
    assert null_range.get_defensive_rating("arm_strength") == pytest.approx(65.0, abs=1e-3)

    null_arm = Player(name="Null Arm", ratings={"arm_strength": None, "speed": 70.0, "fielding": 70.0})
    assert null_arm.get_defensive_rating("arm_strength") == pytest.approx(65.0, abs=1e-3)


def test_player_glove_range_and_max_vertical_reach():
    # Elite fielder (height 6'4", fielding 95, range 95)
    tall_elite = Player(
        name="Tall Elite",
        vitals={"height": "6'4\""},
        ratings={"fielding": 95.0, "range": 95.0},
    )
    # glove_range matches get_glove_range_ft() and get_glove_radius_ft()
    assert tall_elite.glove_range == pytest.approx(3.2 + (95.0 / 100.0) * 2.3, abs=1e-3)
    assert tall_elite.get_glove_range_ft() == tall_elite.glove_range
    # Max vertical reach: standing reach (6.33 * 1.33 = ~8.44 ft) + leap (~2.4 ft) ~ 10.8 ft
    assert 10.0 <= tall_elite.get_max_vertical_reach_ft() <= 11.0

    # Short average fielder (height 5'9", fielding 50, range 50)
    short_avg = Player(
        name="Short Avg",
        vitals={"height": "5'9\""},
        ratings={"fielding": 50.0, "range": 50.0},
    )
    assert short_avg.glove_range == pytest.approx(3.2 + (50.0 / 100.0) * 2.3, abs=1e-3)
    assert 8.5 <= short_avg.get_max_vertical_reach_ft() <= 9.8


def test_position_weights_sum_to_one():
    for pos, weights in POSITION_WEIGHTS.items():
        assert sum(weights.values()) == pytest.approx(1.0, abs=1e-4), f"{pos} weights do not sum to 1.0"


def test_height_inches_parsing():
    assert Player(name="P1", vitals={"height": "6'2\""}).get_height_inches() == 74
    assert Player(name="P2", vitals={"height": "6-4"}).get_height_inches() == 76
    assert Player(name="P3", vitals={"height": 72}).get_height_inches() == 72
    assert Player(name="P4", vitals={"height": "75"}).get_height_inches() == 75
    assert Player(name="P5", vitals={}).get_height_inches() is None


def test_ss_gates():
    # SS requires Range >= 60 (-15) and Arm >= 55 (-15)
    ss = Player(name="Shortstop", ratings={"range": 55.0, "arm_strength": 50.0})
    passed, penalty, reasons = ss.check_position_gates("SS")
    assert passed is False
    assert penalty == 30.0
    assert len(reasons) == 2


def test_1b_height_or_fielding_gate():
    # 1B requires Height >= 74 inches OR Fielding >= 65 (-10)
    p1 = Player(name="Tall 1B", vitals={"height": "6'3\""}, ratings={"fielding": 50.0})
    passed, penalty, _ = p1.check_position_gates("1B")
    assert passed is True
    assert penalty == 0.0

    p2 = Player(name="Short 1B", vitals={"height": "5'10\""}, ratings={"fielding": 75.0})
    passed, penalty, _ = p2.check_position_gates("1B")
    assert passed is True
    assert penalty == 0.0

    p3 = Player(name="Unfit 1B", vitals={"height": "5'10\""}, ratings={"fielding": 50.0})
    passed, penalty, reasons = p3.check_position_gates("1B")
    assert passed is False
    assert penalty == 10.0


def test_cf_gate_and_full_score():
    # CF requires Range >= 65 (-20)
    cf = Player(
        name="Speedy CF",
        position="CF",
        ratings={
            "range": 80.0,
            "reaction": 75.0,
            "route_efficiency": 85.0,
            "arm_strength": 70.0,
            "arm_accuracy": 70.0,
            "fielding": 75.0,
        },
    )
    score = cf.calculate_position_rating("CF", games_at_position=200)
    assert 78.2 <= score <= 78.5

    rookie_score = cf.calculate_position_rating("CF", games_at_position=0)
    assert rookie_score == pytest.approx(78.35 * 0.65, abs=0.15)


def test_player_serialization_round_trip():
    initial = Player(
        name="Mookie Betts",
        position="RF",
        ratings={
            "range": 88.0,
            "reaction": 92.0,
            "route_efficiency": 90.0,
            "arm_strength": 85.0,
            "fielding": 95.0,
            "transfer_speed": 88.0,
            "arm_accuracy": 82.0,
            "body_control": 90.0,
            "positioning": 85.0,
            "baseball_iq": 94.0,
        },
    )
    d = initial.to_dict()
    hydrated = Player.from_dict(d)
    for k in DEFENSIVE_RATING_KEYS:
        assert hydrated.get_defensive_rating(k) == initial.get_defensive_rating(k)


def test_roster_store_hydrates_position_players_with_defensive_ratings():
    from backend.database.roster_store import RosterStore

    store = RosterStore()
    store.warmup(force=True)
    teams = store.get_all_teams()
    assert len(teams) > 0
    first_team = teams[0]
    roster = store.get_roster(first_team["id"])
    assert roster is not None
    position_players = roster.get("position_players", [])
    if position_players:
        p = position_players[0]
        assert p.get_defensive_rating("range") > 0.0
        assert p.get_defensive_rating("reaction") > 0.0
        assert p.get_defensive_rating("fielding") > 0.0
        assert "route_efficiency" in p.ratings
        assert "arm_strength" in p.ratings



