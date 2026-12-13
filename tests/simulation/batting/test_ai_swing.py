import random
from backend.engine.batting_engine.ai_swing import CpuSwingPlanner
from backend.engine.batting_engine.bat import Bat
from backend.engine.batting_engine.batter_info import BatterInstanceManager


def _ratings(power=75.0, contact=75.0, vision=75.0, hand="R"):
    return BatterInstanceManager.get_adjusted_ratings(
        {
            "id": 1,
            "name": "CPU Test",
            "handedness": hand,
            "ratings": {"power": power, "contact": contact, "vision": vision, "speed": 60.0},
        },
        pitcher_hand="R",
    )


def _delivery(cat="HEART", is_strike=True, x=0.0, z=2.5, velo=93.0, eff=80.0, hb=4.0, ivb=10.0):
    return {
        "selected_pitch": "4-Seam Fastball",
        "pitch_category": "Fastball",
        "velocity_mph": velo,
        "release_speed_mph": velo,
        "horizontal_break_in": hb,
        "induced_vertical_break_in": ivb,
        "realized_x": x,
        "realized_z": z,
        "realized_zone_cat": cat,
        "is_strike": is_strike,
        "pitch_effectiveness": eff,
    }


def test_tier_probabilities_respond_to_contact_zone_and_effectiveness():
    hi_contact = _ratings(contact=95.0, vision=95.0)
    lo_contact = _ratings(contact=35.0, vision=35.0)
    planner_hi = CpuSwingPlanner(hi_contact, Bat.from_ratings(hi_contact), rng=random.Random(1))
    planner_lo = CpuSwingPlanner(lo_contact, Bat.from_ratings(lo_contact), rng=random.Random(1))

    heart = _delivery(cat="HEART", eff=40.0)
    chase = _delivery(cat="CHASE", is_strike=False, x=1.05, z=1.35, eff=95.0)

    probs_hi_heart = planner_hi.compute_tier_probabilities(heart)
    probs_lo_chase = planner_lo.compute_tier_probabilities(chase)
    assert abs(sum(probs_hi_heart.values()) - 1.0) < 1e-9
    assert abs(sum(probs_lo_chase.values()) - 1.0) < 1e-9
    assert probs_hi_heart["BARREL"] > probs_lo_chase["BARREL"]
    assert probs_lo_chase["WHIFF"] > probs_hi_heart["WHIFF"]


def test_planned_swings_match_rolled_tier_in_bat_solver():
    ratings = _ratings(power=82.0, contact=80.0, vision=78.0)
    bat = Bat.from_ratings(ratings)
    planner = CpuSwingPlanner(ratings, bat, rng=random.Random(2026))

    for cat, strike, x, z in [
        ("HEART", True, 0.0, 2.5),
        ("SHADOW", True, -0.72, 1.75),
        ("CHASE", False, 1.02, 3.55),
    ]:
        delivery = _delivery(cat=cat, is_strike=strike, x=x, z=z)
        for _ in range(25):
            swing = planner.plan_swing(delivery, actual_zone_name="heart", balls=1, strikes=1)
            result = bat.resolve_swing(delivery, swing, actual_zone_name="heart")
            if swing.intended_tier in ("BARREL", "BAD_CONTACT"):
                assert result.contacted is True
            elif swing.intended_tier == "WHIFF":
                assert result.contacted is False


def test_cpu_swing_planner_barrel_ev_exceeds_bad_contact_and_rates_are_realistic():
    ratings = _ratings(power=75.0, contact=75.0, vision=75.0)
    bat = Bat.from_ratings(ratings)
    planner = CpuSwingPlanner(ratings, bat, rng=random.Random(101))
    delivery = _delivery(cat="SHADOW", is_strike=True, x=0.65, z=2.1, eff=80.0)

    barrel_evs = []
    bad_evs = []
    whiff_count = 0
    total = 400
    for _ in range(total):
        swing = planner.plan_swing(delivery, actual_zone_name="shadow", balls=1, strikes=1)
        result = bat.resolve_swing(delivery, swing, actual_zone_name="shadow")
        if swing.intended_tier == "BARREL":
            assert result.contacted is True and result.exit_velocity_mph is not None
            barrel_evs.append(result.exit_velocity_mph)
        elif swing.intended_tier == "BAD_CONTACT":
            assert result.contacted is True and result.exit_velocity_mph is not None
            bad_evs.append(result.exit_velocity_mph)
        else:
            whiff_count += 1

    barrel_rate = len(barrel_evs) / total
    whiff_rate = whiff_count / total
    assert 0.05 <= barrel_rate <= 0.16
    assert 0.14 <= whiff_rate <= 0.35
    assert sum(barrel_evs) / len(barrel_evs) > sum(bad_evs) / len(bad_evs)


def test_cpu_swing_planner_handles_breaking_offspeed_and_approaches():
    ratings = _ratings(power=75.0, contact=75.0, vision=75.0)
    bat = Bat.from_ratings(ratings)
    planner = CpuSwingPlanner(ratings, bat, rng=random.Random(77))

    for pitch_cat, hb, ivb, velo in [
        ("Breaking", -10.0, -6.0, 81.0),
        ("OffSpeed", 12.0, 4.0, 84.0),
    ]:
        delivery = {
            **_delivery(cat="SHADOW", is_strike=True, x=-0.5, z=1.9, velo=velo, eff=82.0, hb=hb, ivb=ivb),
            "pitch_category": pitch_cat,
        }
        p_contact = planner.compute_tier_probabilities(delivery, balls=1, strikes=2, approach_mode="CONTACT")
        p_aggr = planner.compute_tier_probabilities(delivery, balls=1, strikes=2, approach_mode="AGGRESSIVE")
        p_pat = planner.compute_tier_probabilities(delivery, balls=1, strikes=2, approach_mode="PATIENT")
        assert abs(sum(p_contact.values()) - 1.0) < 1e-9
        assert abs(sum(p_pat.values()) - 1.0) < 1e-9
        assert p_contact["WHIFF"] < p_aggr["WHIFF"]

        for _ in range(15):
            swing = planner.plan_swing(delivery, actual_zone_name="lower-in", balls=1, strikes=2, approach_mode="CONTACT")
            res = bat.resolve_swing(delivery, swing, actual_zone_name="lower-in")
            if swing.intended_tier in ("BARREL", "BAD_CONTACT"):
                assert res.contacted is True
            else:
                assert res.contacted is False


def test_topped_grounder_commits_realistic_charge_and_horizontal_contact():
    delivery = _delivery(cat="HEART", is_strike=True, x=0.0, z=2.5, velo=93.0, eff=80.0)
    for power in (40.0, 65.0, 90.0):
        ratings = _ratings(power=power, contact=70.0, vision=70.0)
        bat = Bat.from_ratings(ratings)
        planner = CpuSwingPlanner(ratings, bat, rng=random.Random(303 + int(power)))

        charges = []
        dx_offsets = []
        sprays = []
        for _ in range(120):
            swing = planner._sample_bad_contact(
                delivery,
                realized_x=0.0,
                realized_z=2.5,
                charge=0.75,
                approach="AUTO",
                actual_zone_name="heart",
                pitcher_hand="R",
            )
            res = bat.resolve_swing(delivery, swing, actual_zone_name="heart")
            if (
                res.contacted
                and res.launch_angle_deg is not None
                and res.launch_angle_deg < 10.0
                and res.spray_angle_deg is not None
                and abs(res.spray_angle_deg) <= 45.0
            ):
                charges.append(swing.charge)
                dx_offsets.append(abs(swing.aim_x - delivery["realized_x"]))
                sprays.append(res.spray_angle_deg)

        assert len(charges) >= 15
        median_charge = sorted(charges)[len(charges) // 2]
        assert median_charge >= 0.50, f"power={power}: expected committed median charge >= 0.50, got {median_charge}"
        median_dx = sorted(dx_offsets)[len(dx_offsets) // 2]
        assert median_dx <= 0.35
        assert any(s < 0.0 for s in sprays) and any(s > 0.0 for s in sprays)


def test_cpu_groundball_ev_distribution_matches_mlb_bands():
    ratings = _ratings(power=65.0, contact=65.0, vision=65.0)
    bat = Bat.from_ratings(ratings)
    planner = CpuSwingPlanner(ratings, bat, rng=random.Random(2026))
    deliveries = [
        _delivery(cat="HEART", is_strike=True, x=0.0, z=2.5, velo=93.0, eff=80.0),
        _delivery(cat="SHADOW", is_strike=True, x=0.55, z=2.0, velo=91.0, eff=80.0),
    ]

    gb_evs = []
    idx = 0
    while len(gb_evs) < 250 and idx < 4000:
        d = deliveries[idx % len(deliveries)]
        idx += 1
        swing = planner.plan_swing(d, actual_zone_name="heart", balls=1, strikes=1)
        res = bat.resolve_swing(d, swing, actual_zone_name="heart")
        if (
            res.contacted
            and res.exit_velocity_mph is not None
            and res.launch_angle_deg is not None
            and res.launch_angle_deg < 10.0
            and res.spray_angle_deg is not None
            and abs(res.spray_angle_deg) <= 45.0
        ):
            gb_evs.append(res.exit_velocity_mph)

    assert len(gb_evs) == 250
    mean_ev = sum(gb_evs) / len(gb_evs)
    soft_frac = sum(1 for e in gb_evs if e < 80.0) / len(gb_evs)
    hard_frac = sum(1 for e in gb_evs if e >= 95.0) / len(gb_evs)
    assert 82.0 <= mean_ev <= 91.0, f"Mean GB EV {mean_ev:.1f} outside [82.0, 91.0]"
    assert soft_frac < 0.45, f"Soft GB fraction {soft_frac:.3f} too high (>= 0.45)"
    assert hard_frac >= 0.15, f"Hard GB fraction {hard_frac:.3f} too low (< 0.15)"
