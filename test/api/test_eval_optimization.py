from ai_travel_agent.api import eval_optimization as eo


def _itin(acts, label="Lunch"):
    return {"days": [{"sections": [{"label": label, "activities": acts}]}]}


def test_tw_violation_lunch_ok():
    v, checked = eo.time_window_violations(_itin([{"name": "L", "time": "12:00"}]))
    assert (v, checked) == (0, 1)


def test_tw_violation_lunch_late():
    v, checked = eo.time_window_violations(_itin([{"name": "L", "time": "15:30"}]))
    assert (v, checked) == (1, 1)


def test_preference_adherence_full():
    itin = _itin([{"name": "Museum"}])
    pp = {"activities": [
        {"id": "1", "name": "Museum", "preference": "must_have"},
        {"id": "2", "name": "Trap", "preference": "rejected"},
    ], "attractions": [], "hotels": []}
    assert eo.preference_adherence(itin, pp) == 1.0


def test_preference_adherence_violation():
    itin = _itin([{"name": "Trap"}])
    pp = {"activities": [
        {"id": "1", "name": "Museum", "preference": "must_have"},
        {"id": "2", "name": "Trap", "preference": "rejected"},
    ], "attractions": [], "hotels": []}
    assert eo.preference_adherence(itin, pp) == 0.0


def test_compute_metrics_reads_diagnostics():
    m = eo.compute_optimization_metrics(_itin([{"name": "X", "time": "12:00"}]),
                                        {"total_utility": 42.0})
    assert m["total_utility"] == 42.0
    assert m["tw_violation_rate"] == 0.0


# ── backbone feasibility helpers ──────────────────────────────────────────────

def _stop(name, clock, dur=90, lat=16.06, lng=108.22, type=None):
    s = {"name": name, "arrival_clock": clock, "duration_mins": dur, "lat": lat, "lng": lng}
    if type:
        s["type"] = type
    return s


def _feasible_day():
    # hotel 09:00 → A 09:10 (90m) → lunch 12:00 (60m) → B 13:30 (90m) → dinner 18:30 → return 19:30
    return [
        _stop("Hotel", "09:00", dur=0, type="depot"),
        _stop("A", "09:10", dur=90, lat=16.07, lng=108.23),
        _stop("Lunch1", "12:00", dur=60, lat=16.071, lng=108.231, type="lunch"),
        _stop("B", "13:30", dur=90, lat=16.05, lng=108.21),
        _stop("Dinner1", "18:30", dur=75, lat=16.062, lng=108.221, type="dinner"),
        _stop("Hotel", "20:00", dur=0, type="hotel_return"),
    ]


def test_schedule_consistency_feasible():
    bb = {"Day_1": _feasible_day()}
    v, checked = eo.schedule_consistency_violations(bb)
    assert v == 0 and checked > 0


def test_schedule_consistency_teleport():
    # A at 09:00 dwell 120 min; B claims 09:30 — impossible (needs >= ~11:00)
    bb = {"Day_1": [
        _stop("A", "09:00", dur=120, lat=16.06, lng=108.22),
        _stop("B", "09:30", dur=60, lat=16.50, lng=108.90),  # far + too soon
    ]}
    v, checked = eo.schedule_consistency_violations(bb)
    assert v == 1 and checked == 1


def test_budget_overflow_fullday():
    over, n = eo.budget_overflow({"Day_1": [_stop("X", "22:30", type="hotel_return")]}, "full_days")
    assert (over, n) == (1, 1)
    over2, _ = eo.budget_overflow({"Day_1": [_stop("X", "19:00", type="hotel_return")]}, "full_days")
    assert over2 == 0


def test_budget_overflow_checkout_final_day():
    bb = {
        "Day_1": [_stop("X", "19:00", type="hotel_return")],
        "Day_2": [_stop("Y", "14:00", type="hotel_return")],  # past noon checkout
    }
    over, n = eo.budget_overflow(bb, "days_nights")
    assert (over, n) == (1, 2)  # only final day overflows


def test_constraint_satisfaction_all_valid():
    bb = {"Day_1": _feasible_day(), "Day_2": _feasible_day()}
    assert eo.constraint_satisfaction(bb, "full_days") == 1.0


def test_constraint_satisfaction_one_bad_day():
    bad = [
        _stop("A", "09:00", dur=120, lat=16.06, lng=108.22),
        _stop("Lunch1", "15:30", dur=60, lat=16.50, lng=108.90, type="lunch"),  # out of window + teleport
    ]
    bb = {"Day_1": _feasible_day(), "Day_2": bad}
    assert eo.constraint_satisfaction(bb, "full_days") == 0.5


def test_constraint_satisfaction_empty():
    assert eo.constraint_satisfaction({}, "full_days") == 0.0


# ── travel efficiency (transit share) ─────────────────────────────────────────

def test_travel_efficiency_simple_day():
    # depot→A: ~5 km (~12 min), A dwell 90; A→hotel: ~5 km (~12 min)
    bb = {"Day_1": [
        _stop("H", "09:00", dur=0, lat=16.06, lng=108.22, type="depot"),
        _stop("A", "09:15", dur=90, lat=16.10, lng=108.24),
        _stop("H", "11:00", dur=0, lat=16.06, lng=108.22, type="hotel_return"),
    ]}
    share = eo.travel_efficiency(bb)
    # two legs of ~12 min travel each (~24) vs 90 dwell → ~24/114 ≈ 0.21
    assert 0.15 < share < 0.30


def test_travel_efficiency_compact_beats_zigzag():
    compact = {"Day_1": [
        _stop("H", "09:00", dur=0, lat=16.06, lng=108.22, type="depot"),
        _stop("A", "09:10", dur=90, lat=16.07, lng=108.23),
        _stop("B", "11:00", dur=90, lat=16.08, lng=108.24),
        _stop("H", "12:30", dur=0, lat=16.06, lng=108.22, type="hotel_return"),
    ]}
    zigzag = {"Day_1": [
        _stop("H", "09:00", dur=0, lat=16.06, lng=108.22, type="depot"),
        _stop("B", "09:40", dur=90, lat=16.08, lng=108.24),
        _stop("A", "11:40", dur=90, lat=16.07, lng=108.23),  # backtrack toward depot then out
        _stop("FAR", "13:30", dur=90, lat=16.30, lng=108.50),  # long detour
        _stop("H", "15:30", dur=0, lat=16.06, lng=108.22, type="hotel_return"),
    ]}
    assert eo.travel_efficiency(compact) < eo.travel_efficiency(zigzag)


def test_travel_efficiency_empty():
    assert eo.travel_efficiency({}) == 0.0
