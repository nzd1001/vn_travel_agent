"""Analyze a benchmark results CSV: summary tables, paired significance tests, charts.

Usage:
    python scripts/analyze_benchmark.py exports/benchmark/benchmark_results_<ts>.csv
        [--out-dir exports/benchmark]

Outputs (under --out-dir):
    analysis_<csvname>.md     — markdown summary tables + Wilcoxon tests (thesis-paste ready)
    figs/<csvname>_*.png      — grouped bar charts per metric family
"""

import argparse
import os
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.stats import wilcoxon

PROPOSED = "Proposed System"

# metric column -> (pretty label, higher_is_better)
METRICS = {
    "overall_judge": ("Judge: overall", True),
    "authenticity": ("Judge: authenticity", True),
    "diversity": ("Judge: diversity", True),
    "interest_fit": ("Judge: interest fit", True),
    "total_utility": ("Collected utility", True),
    "constraint_satisfaction": ("Constraint satisfaction", True),
    "travel_efficiency": ("Travel efficiency (transit share)", False),
    "pref_adherence": ("Preference adherence", True),
    "grounding_rate": ("Place verification rate", True),
    "coord_err_km": ("Median coord error (km)", False),
    "travel_realism_pct": ("Travel-time realism", True),
    "coverage": ("Coverage", True),
    "density": ("Activity density", True),
    "completeness": ("Info completeness", True),
    "avg_travel_min": ("Avg travel (min)", False),
    "avg_travel_km": ("Avg travel (km)", False),
    "latency_sec": ("Latency (s)", False),
    "total_tokens": ("Total tokens", False),
    "est_cost_usd": ("Est. LLM cost (USD)", False),
    "tool_calls": ("Tool calls", False),
}

FIG_FAMILIES = {
    "optimizer": ["constraint_satisfaction", "travel_efficiency", "pref_adherence"],
    "judge": ["authenticity", "diversity", "interest_fit", "overall_judge"],
    "grounding": ["grounding_rate", "travel_realism_pct"],
    "structural": ["coverage", "completeness"],
    "efficiency": ["latency_sec", "est_cost_usd"],
}


def load(csv_path: str) -> pd.DataFrame:
    df = pd.read_csv(csv_path)
    df = df[df["status"] == "ok"].copy()
    for col in METRICS:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def summary_table(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    conditions = list(df["condition"].unique())
    for col, (label, _) in METRICS.items():
        if col not in df.columns:
            continue
        row = {"Metric": label}
        for cond in conditions:
            vals = df.loc[df["condition"] == cond, col].dropna()
            row[cond] = f"{vals.mean():.3f} ± {vals.std():.3f}" if len(vals) else "—"
        rows.append(row)
    return pd.DataFrame(rows)


def paired_tests(df: pd.DataFrame) -> pd.DataFrame:
    """Wilcoxon signed-rank: Proposed vs each baseline, paired by test case
    (case-level means across runs)."""
    rows = []
    baselines = [c for c in df["condition"].unique() if c != PROPOSED]
    case_means = df.groupby(["condition", "id"]).mean(numeric_only=True)

    for col, (label, higher_better) in METRICS.items():
        if col not in df.columns:
            continue
        for base in baselines:
            try:
                prop = case_means.loc[PROPOSED][col]
                bl = case_means.loc[base][col]
            except KeyError:
                continue
            joined = pd.concat([prop, bl], axis=1, keys=["prop", "base"]).dropna()
            if len(joined) < 5:
                continue
            diff = joined["prop"] - joined["base"]
            if (diff == 0).all():
                stat, p = np.nan, 1.0
            else:
                stat, p = wilcoxon(joined["prop"], joined["base"])
            if diff.mean() == 0:
                direction = "tie"
            elif (diff.mean() > 0) == higher_better:
                direction = "Proposed better"
            else:
                direction = "Baseline better"
            rows.append({
                "Metric": label,
                "Comparison": f"Proposed vs {base}",
                "n pairs": len(joined),
                "Mean diff (Prop−Base)": f"{diff.mean():.3f}",
                "Wilcoxon p": f"{p:.4f}",
                "Significant (p<0.05)": "yes" if p < 0.05 else "no",
                "Direction": direction,
            })
    return pd.DataFrame(rows)


def make_charts(df: pd.DataFrame, fig_dir: Path, stem: str):
    fig_dir.mkdir(parents=True, exist_ok=True)
    conditions = list(df["condition"].unique())
    written = []
    for family, cols in FIG_FAMILIES.items():
        cols = [c for c in cols if c in df.columns]
        if not cols:
            continue
        fig, ax = plt.subplots(figsize=(1.8 * len(cols) + 2, 4))
        x = np.arange(len(cols))
        width = 0.8 / max(len(conditions), 1)
        for ci, cond in enumerate(conditions):
            means = [df.loc[df["condition"] == cond, c].dropna().mean() for c in cols]
            stds = [df.loc[df["condition"] == cond, c].dropna().std() for c in cols]
            ax.bar(x + ci * width, means, width, yerr=stds, capsize=3, label=cond)
        ax.set_xticks(x + width * (len(conditions) - 1) / 2)
        ax.set_xticklabels([METRICS[c][0] for c in cols], rotation=15, ha="right")
        ax.set_title(f"{family.capitalize()} metrics by condition")
        ax.legend()
        fig.tight_layout()
        out = fig_dir / f"{stem}_{family}.png"
        fig.savefig(out, dpi=150)
        plt.close(fig)
        written.append(out)
    return written


def main():
    parser = argparse.ArgumentParser(description="Analyze benchmark CSV results.")
    parser.add_argument("csv_path", help="Path to benchmark results CSV.")
    parser.add_argument("--out-dir", default="exports/benchmark", help="Output directory.")
    args = parser.parse_args()

    df = load(args.csv_path)
    if df.empty:
        raise SystemExit("No 'ok' rows in CSV — nothing to analyze.")

    stem = Path(args.csv_path).stem
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    summary = summary_table(df)
    tests = paired_tests(df)
    figs = make_charts(df, out_dir / "figs", stem)

    n_cases = df["id"].nunique()
    n_runs = df.groupby(["condition", "id"]).size().max()
    judge_models = ", ".join(sorted(df["judge_model"].dropna().unique())) if "judge_model" in df.columns else "?"

    md = [
        f"# Benchmark Analysis — `{stem}`",
        "",
        f"- Test cases: {n_cases} | Max runs per case: {n_runs} | Conditions: {', '.join(df['condition'].unique())}",
        f"- Judge model: {judge_models}",
        f"- Rows analyzed (status=ok): {len(df)}",
        "",
        "## Per-condition summary (mean ± std)",
        "",
        summary.to_markdown(index=False),
        "",
        "## Paired significance tests (Wilcoxon signed-rank, paired by test case)",
        "",
        tests.to_markdown(index=False) if not tests.empty else "_Not enough paired data._",
        "",
        "## Figures",
        "",
        *[f"![{f.stem}](figs/{f.name})" for f in figs],
        "",
    ]

    out_md = out_dir / f"analysis_{stem}.md"
    out_md.write_text("\n".join(md), encoding="utf-8")
    print(f"Wrote {out_md}")
    for f in figs:
        print(f"Wrote {f}")


if __name__ == "__main__":
    main()
