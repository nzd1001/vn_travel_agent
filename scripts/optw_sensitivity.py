"""Sweep the per-day time budget and record collected utility (OP-TW sensitivity)."""
import argparse
import csv
import os

from ai_travel_agent.optimization.optw import solve_travel_itinerary


def sweep_budget(agent_state: dict, hours_list: list[float]) -> list[dict]:
    rows = []
    for h in hours_list:
        st = dict(agent_state)
        st["final_day_departure"] = {"hour": 9 + int(h), "minute": 0, "friction_buffer_mins": 0}
        result = solve_travel_itinerary(st)
        diag = result.get("diagnostics", {"total_utility": 0.0, "selected": []})
        rows.append({
            "budget_hours": h,
            "total_utility": diag["total_utility"],
            "n_selected": len(diag.get("selected", [])),
        })
    return rows


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="exports/benchmark/optw_sensitivity.csv")
    args = p.parse_args()
    state = {
        "hotel_info": {"name": "H", "lat": 16.06, "lng": 108.22},
        "raw_attractions": [
            {"id": str(i), "name": f"A{i}", "lat": 16.06 + i * 0.01, "lng": 108.22,
             "duration_mins": 90, "utility": 10.0 * (i + 1)} for i in range(6)
        ],
        "day_1_arrival": {"hour": 9, "minute": 0, "friction_buffer_mins": 0},
        "total_days": 1,
    }
    rows = sweep_budget(state, [1, 2, 3, 4, 5, 6, 7, 8])
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["budget_hours", "total_utility", "n_selected"])
        w.writeheader()
        w.writerows(rows)
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        plt.figure(figsize=(6, 4))
        plt.plot([r["budget_hours"] for r in rows], [r["total_utility"] for r in rows], marker="o")
        plt.xlabel("Daily time budget (hours)"); plt.ylabel("Total utility collected")
        plt.title("OP-TW utility vs time budget"); plt.tight_layout()
        fig = args.out.replace(".csv", ".png")
        plt.savefig(fig, dpi=150)
        print("Wrote", fig)
    except Exception as e:
        print("chart skipped:", e)
    print("Wrote", args.out)


if __name__ == "__main__":
    main()
