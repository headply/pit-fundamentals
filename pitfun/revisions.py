"""Detect and measure revisions.

A revision is the same company, same field, same period, carrying a different
value in a later filing. Re-reporting an unchanged figure in a later filing is
not a revision, and is excluded.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

PERIOD_KEY = ["cik", "ticker", "field", "unit", "period_start", "period_end"]


def revision_events(df: pd.DataFrame) -> pd.DataFrame:
    """One row per change in value, with the lag and size of the change."""
    if df.empty:
        return pd.DataFrame()

    d = df.sort_values(PERIOD_KEY + ["filed", "accn"]).copy()
    g = d.groupby(PERIOD_KEY, dropna=False)
    d["prev_value"] = g["value"].shift(1)
    d["prev_filed"] = g["filed"].shift(1)
    d["prev_accn"] = g["accn"].shift(1)

    ev = d[d["prev_value"].notna() & (d["value"] != d["prev_value"])].copy()
    if ev.empty:
        return pd.DataFrame()

    ev["abs_change"] = ev["value"] - ev["prev_value"]
    denom = ev["prev_value"].abs().replace(0, np.nan)
    ev["pct_change"] = ev["abs_change"] / denom * 100
    ev["lag_days"] = (ev["filed"] - ev["prev_filed"]).dt.days
    ev["sign_flip"] = np.sign(ev["value"]) != np.sign(ev["prev_value"])

    cols = PERIOD_KEY + [
        "period_type", "prev_value", "value", "abs_change", "pct_change",
        "prev_filed", "filed", "prev_accn", "accn",
        "lag_days", "sign_flip", "form",
    ]
    return ev[cols].reset_index(drop=True)


def period_summary(df: pd.DataFrame) -> pd.DataFrame:
    """One row per (company, field, period): was it ever revised, and by how much."""
    if df.empty:
        return pd.DataFrame()

    d = df.sort_values(PERIOD_KEY + ["filed", "accn"])
    g = d.groupby(PERIOD_KEY, dropna=False)

    out = g.agg(
        period_type=("period_type", "first"),
        n_filings=("accn", "nunique"),
        n_distinct_values=("value", "nunique"),
        first_value=("value", "first"),
        final_value=("value", "last"),
        first_filed=("filed", "first"),
        final_filed=("filed", "last"),
    ).reset_index()

    out["revised"] = out["n_distinct_values"] > 1
    out["total_change"] = out["final_value"] - out["first_value"]
    denom = out["first_value"].abs().replace(0, np.nan)
    out["total_pct_change"] = out["total_change"] / denom * 100
    out["settle_days"] = (out["final_filed"] - out["first_filed"]).dt.days
    return out


def headline_stats(summary: pd.DataFrame) -> dict:
    """The numbers that belong in a summary paragraph."""
    if summary.empty:
        return {}
    rev = summary[summary["revised"]]
    material = rev[rev["total_pct_change"].abs() >= 1.0]
    large = rev[rev["total_pct_change"].abs() >= 10.0]
    return {
        "periods": int(len(summary)),
        "companies": int(summary["cik"].nunique()),
        "revised": int(len(rev)),
        "revised_pct": round(len(rev) / len(summary) * 100, 1),
        "material_1pct": int(len(material)),
        "material_1pct_share": round(len(material) / len(summary) * 100, 1),
        "large_10pct": int(len(large)),
        "large_10pct_share": round(len(large) / len(summary) * 100, 1),
        "median_abs_pct": round(float(rev["total_pct_change"].abs().median()), 2) if len(rev) else None,
        "p90_abs_pct": round(float(rev["total_pct_change"].abs().quantile(0.90)), 2) if len(rev) else None,
        "median_settle_days": int(rev["settle_days"].median()) if len(rev) else None,
        "p90_settle_days": int(rev["settle_days"].quantile(0.90)) if len(rev) else None,
        "sign_flips": int((np.sign(rev["final_value"]) != np.sign(rev["first_value"])).sum()) if len(rev) else 0,
    }
