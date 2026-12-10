import math

from backend.api.app import create_app
from backend.api.routes import _parse_swing_input


def test_api_throw_returns_bat_spec_and_cpu_swing_plan():
    client = create_app().test_client()
    client.post("/api/start_game", json={"seed": 2026})
    res = client.post(
        "/api/pitch/throw",
        json={"pitch_intent": "STRIKE", "target_zone": "heart", "batter_approach": "AGGRESSIVE"},
    )
    assert res.status_code == 200
    body = res.get_json()
    assert body["bat_spec"]["batter_side"] in ("L", "R")
    assert "should_swing" in body["cpu_swing_plan"]


def test_api_throw_forwards_batter_approach_validation():
    client = create_app().test_client()
    client.post("/api/start_game", json={"seed": 2026})
    res = client.post(
        "/api/pitch/throw",
        json={"pitch_intent": "STRIKE", "target_zone": "heart", "batter_approach": "RECKLESS"},
    )
    assert res.status_code == 400


def test_api_pitch_resolve_accepts_swing_input_and_degrades_malformed_to_whiff():
    client = create_app().test_client()
    client.post("/api/start_game", json={"seed": 2026})
    thrown = client.post(
        "/api/pitch/throw",
        json={"pitch_intent": "STRIKE", "target_zone": "heart"},
    ).get_json()
    rx = thrown["execution"]["realized_x"]
    rz = thrown["execution"]["realized_z"]

    hit_res = client.post(
        "/api/pitch/resolve",
        json={
            "batter_decision": "SWING",
            "swing_input": {"aim_x": rx, "aim_y": rz, "timing_offset_ms": 0.0, "charge": 0.8},
        },
    )
    assert hit_res.status_code == 200
    assert hit_res.get_json()["pitch_details"]["exit_velocity_mph"] is not None

    client.post("/api/pitch/throw", json={"pitch_intent": "STRIKE", "target_zone": "heart"})
    bad_res = client.post(
        "/api/pitch/resolve",
        data='{"batter_decision": "SWING", "swing_input": {"aim_x": NaN, "aim_y": 2.5}}',
        content_type="application/json",
    )
    assert bad_res.status_code == 200
    assert bad_res.get_json()["pitch_details"]["pitch_result"] == "SWINGING_STRIKE"


def test_api_practice_resolve_accepts_swing_input_and_degrades_nan_to_whiff():
    client = create_app().test_client()
    client.post("/api/start_game", json={"seed": 2026})
    client.post("/api/practice/start")
    thrown = client.post(
        "/api/practice/pitch/throw",
        json={"pitch_name": "4-Seam Fastball", "target_zone": "heart", "target_x": 0.0, "target_z": 2.5},
    ).get_json()
    rx = thrown["execution"]["realized_x"]
    rz = thrown["execution"]["realized_z"]

    hit_res = client.post(
        "/api/practice/pitch/resolve",
        json={
            "batter_decision": "SWING",
            "swing_input": {"aim_x": rx, "aim_y": rz, "timing_offset_ms": 0.0, "charge": 0.8},
        },
    )
    assert hit_res.status_code == 200
    assert hit_res.get_json()["pitch_details"]["exit_velocity_mph"] is not None

    client.post(
        "/api/practice/pitch/throw",
        json={"pitch_name": "4-Seam Fastball", "target_zone": "heart", "target_x": 0.0, "target_z": 2.5},
    )
    bad_res = client.post(
        "/api/practice/pitch/resolve",
        data='{"batter_decision": "SWING", "swing_input": {"aim_x": "bad", "aim_y": 2.5}}',
        content_type="application/json",
    )
    assert bad_res.status_code == 200
    assert bad_res.get_json()["pitch_details"]["pitch_result"] == "SWINGING_STRIKE"


def test_parse_swing_input_sanitization_and_clamping():
    assert _parse_swing_input({}) is None
    assert _parse_swing_input({"swing_input": None}) is None
    assert _parse_swing_input({"swing_input": "not-a-dict"}) == {"invalid": True}
    assert _parse_swing_input({"swing_input": {"aim_x": 0.0}}) == {"invalid": True}
    assert _parse_swing_input({"swing_input": {"aim_x": True, "aim_y": 2.5}}) == {"invalid": True}
    assert _parse_swing_input({"swing_input": {"aim_x": math.nan, "aim_y": 2.5}}) == {"invalid": True}
    assert _parse_swing_input({"swing_input": {"aim_x": 0.0, "aim_y": 2.5, "charge": math.inf}}) == {"invalid": True}

    parsed = _parse_swing_input({"swing_input": {"aim_x": 10.0, "aim_y": -5.0, "timing_offset_ms": -500.0, "charge": 2.0}})
    assert parsed == {
        "aim_x": 3.5,
        "aim_y": 1.0,
        "timing_offset_ms": -150.0,
        "charge": 1.0,
    }

    defaults = _parse_swing_input({"swing_input": {"aim_x": 0.1, "aim_y": 2.5}})
    assert defaults == {
        "aim_x": 0.1,
        "aim_y": 2.5,
        "timing_offset_ms": 0.0,
        "charge": 0.5,
    }


def test_api_practice_resolve_rejects_non_string_batter_approach_with_400():
    client = create_app().test_client()
    client.post("/api/start_game", json={"seed": 2026})
    client.post("/api/practice/start")
    client.post(
        "/api/practice/pitch/throw",
        json={"pitch_name": "4-Seam Fastball", "target_zone": "heart", "target_x": 0.0, "target_z": 2.5},
    )
    bad = client.post(
        "/api/practice/pitch/resolve",
        json={"batter_decision": "TAKE", "batter_approach": 123},
    )
    assert bad.status_code == 400
