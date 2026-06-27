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
