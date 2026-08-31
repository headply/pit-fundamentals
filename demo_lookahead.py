"""Quantify the cost of ignoring `filed`.

Picks a decision date, builds the same screen twice, and compares:

  point-in-time  only filings made on or before the date
  restated       today's values for the same periods

If the two agree, the shortcut is harmless. Where they disagree, a backtest
using the restated series is trading on numbers that did not exist yet.

Usage:
    python demo_lookahead.py [YYYY-MM-DD ...]
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from pitfun.panel import as_of, latest  # noqa: E402

FACTS = ROOT / "out" / "facts.csv.gz"
DEFAULT_DATES = ["2012-01-01", "2014-01-01", "2016-01-01", "2018-01-01", "2020-01-01"]
FIELD = "net_income"


def screen(df: pd.DataFrame, date: str) -> pd.DataFrame:
    """Most recent annual figure known on `date`, one row per company."""
    pit = as_of(df, date)
    pit = pit[pit["period_type"] == "annual"]
    if pit.empty:
        return pit
    idx = pit.sort_values("period_end").groupby("ticker").tail(1).index
    pit = pit.loc[idx, ["ticker", "period_start", "period_end", "value", "filed"]]

    now = latest(df).set_index(["ticker", "period_start", "period_end"])["value"]
    pit = pit.join(
        now.rename("restated"),
        on=["ticker", "period_start", "period_end"],
    )
    pit = pit.rename(columns={"value": "known_then"}).dropna(subset=["restated"])
    pit["diff_pct"] = (pit["restated"] - pit["known_then"]) / pit["known_then"].abs() * 100
    return pit


def main() -> None:
    if not FACTS.exists():
        sys.exit("out/facts.csv.gz missing. Run `python study.py` first.")
    df = pd.read_csv(FACTS, parse_dates=["period_start", "period_end", "filed"])
    df = df[df["field"] == FIELD]

    dates = sys.argv[1:] or DEFAULT_DATES
    print(f"Field: {FIELD}. Screen = each company's most recent annual figure.\n")
    header = f"{'decision date':<15}{'firms':>7}{'differ':>8}{'share':>8}{'>1%':>6}{'>10%':>6}{'rank rho':>10}"
    print(header)
    print("-" * len(header))

    rows = []
    for d in dates:
        s = screen(df, d)
        if s.empty:
            print(f"{d:<15}{'no data':>7}")
            continue
        differ = s[s["known_then"] != s["restated"]]
        big1 = s[s["diff_pct"].abs() > 1]
        big10 = s[s["diff_pct"].abs() > 10]
        rho = s["known_then"].rank().corr(s["restated"].rank(), method="pearson")
        print(f"{d:<15}{len(s):>7}{len(differ):>8}{len(differ)/len(s)*100:>7.1f}%"
              f"{len(big1):>6}{len(big10):>6}{rho:>10.4f}")
        rows.append((d, s))

    # The individual cases that would move a ranking most.
    print("\nLargest disagreements between what was known and what is now reported:")
    print(f"{'date':<13}{'ticker':<8}{'period':<12}{'known then':>15}{'restated':>15}{'gap':>9}")
    allrows = (
        pd.concat([s.assign(date=d) for d, s in rows], ignore_index=True)
        if rows else pd.DataFrame()
    )
    if not allrows.empty:
        worst = allrows.loc[allrows["diff_pct"].abs().sort_values(ascending=False).index].head(12)
        for _, r in worst.iterrows():
            print(f"{r['date']:<13}{r['ticker']:<8}{str(r['period_end'].date()):<12}"
                  f"{r['known_then']/1e9:>14,.2f}B{r['restated']/1e9:>14,.2f}B{r['diff_pct']:>8.1f}%")

    # Top-decile membership churn: does the shortcut change who you would pick?
    print("\nTop-10 membership by earnings level, point-in-time vs restated:")
    for d, s in rows:
        a = set(s.nlargest(10, "known_then")["ticker"])
        b = set(s.nlargest(10, "restated")["ticker"])
        if a == b:
            print(f"  {d}: identical")
        else:
            print(f"  {d}: {len(a - b)} name(s) differ — only in PIT {sorted(a-b)}, "
                  f"only in restated {sorted(b-a)}")

    growth_report(df, dates)


def growth_report(df: pd.DataFrame, dates: list[str]) -> None:
    """Year-on-year growth compounds two revisions, so it distorts far more
    than a level does. This is where the shortcut actually changes decisions."""
    print("\nYear-on-year earnings growth, point-in-time vs restated:")
    header = (f"{'decision date':<15}{'firms':>7}{'differ':>8}{'>5pp':>7}"
              f"{'>20pp':>7}{'sign flips':>12}{'rank rho':>10}")
    print(header)
    print("-" * len(header))

    for d in dates:
        pit = as_of(df, d)
        pit = pit[pit["period_type"] == "annual"]
        if pit.empty:
            continue
        now = latest(df).set_index(["ticker", "period_start", "period_end"])["value"]

        recs = []
        for tk, g in pit.sort_values("period_end").groupby("ticker"):
            if len(g) < 2:
                continue
            cur, prev = g.iloc[-1], g.iloc[-2]
            if prev["value"] == 0:
                continue
            cur_r = now.get((tk, cur["period_start"], cur["period_end"]))
            prev_r = now.get((tk, prev["period_start"], prev["period_end"]))
            if cur_r is None or prev_r is None or prev_r == 0:
                continue
            recs.append({
                "ticker": tk,
                "g_pit": (cur["value"] - prev["value"]) / abs(prev["value"]) * 100,
                "g_res": (cur_r - prev_r) / abs(prev_r) * 100,
            })
        if not recs:
            continue
        gr = pd.DataFrame(recs)
        gr["gap_pp"] = gr["g_res"] - gr["g_pit"]
        differ = (gr["gap_pp"].abs() > 0.05).sum()
        flips = (np.sign(gr["g_pit"]) != np.sign(gr["g_res"])).sum()
        rho = gr["g_pit"].rank().corr(gr["g_res"].rank())
        print(f"{d:<15}{len(gr):>7}{differ:>8}{(gr['gap_pp'].abs()>5).sum():>7}"
              f"{(gr['gap_pp'].abs()>20).sum():>7}{flips:>12}{rho:>10.4f}")


if __name__ == "__main__":
    main()
