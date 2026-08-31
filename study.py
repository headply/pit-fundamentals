"""Run the revision study over the universe and write results to out/.

Usage:
    SEC_UA="Your Name you@example.com" python study.py
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from pitfun import EdgarClient, fetch_facts, resolve_tags  # noqa: E402
from pitfun.revisions import headline_stats, period_summary, revision_events  # noqa: E402
from universe import CIK_OVERRIDES, FIELDS, MIN_FILING_YEARS, UNIVERSE  # noqa: E402

OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)


def build_panel(client: EdgarClient) -> pd.DataFrame:
    tmap = client.ticker_map()
    frames, missing, thin = [], [], []
    t0 = time.time()

    for i, ticker in enumerate(UNIVERSE, 1):
        cik = CIK_OVERRIDES.get(ticker)
        if cik is None:
            entry = tmap.get(ticker) or tmap.get(ticker.replace("-", "."))
            if not entry:
                missing.append(ticker)
                continue
            cik = entry["cik"]

        df = fetch_facts(client, ticker, cik, FIELDS)
        if not df.empty:
            # A company whose history is only a couple of years long is almost
            # always a mapping failure, not a young company. Surface it rather
            # than letting a 4-row Exxon into the study.
            years = df["filed"].dt.year.nunique()
            if years < MIN_FILING_YEARS:
                thin.append((ticker, cik, years, len(df)))
            frames.append(df)
        if i % 20 == 0 or i == len(UNIVERSE):
            print(f"  [{i:3}/{len(UNIVERSE)}] {ticker:6} "
                  f"elapsed={time.time()-t0:5.0f}s cache={client.stats}", flush=True)

    if missing:
        print(f"  not in SEC ticker file, dropped: {missing}")
    if thin:
        print("  WARNING thin history, check for a predecessor CIK:")
        for tk, cik, yrs, n in thin:
            print(f"    {tk:6} CIK {cik:>8}  {yrs} filing years, {n} facts")
    panel = pd.concat(frames, ignore_index=True)
    return resolve_tags(panel)


def main() -> None:
    client = EdgarClient()
    print("Building panel...")
    panel = build_panel(client)
    print(f"\nfacts: {len(panel):,}  companies: {panel['cik'].nunique()}  "
          f"fields: {panel['field'].nunique()}")

    # Restrict to USD money figures; share counts use a different unit and a
    # different notion of revision.
    panel = panel[panel["unit"] == "USD"].copy()
    panel.to_csv(OUT / "facts.csv.gz", index=False, compression="gzip")

    summary = period_summary(panel)
    events = revision_events(panel)
    summary.to_csv(OUT / "period_summary.csv.gz", index=False, compression="gzip")
    events.to_csv(OUT / "revision_events.csv.gz", index=False, compression="gzip")

    stats = headline_stats(summary)
    print("\n=== HEADLINE ===")
    for k, v in stats.items():
        print(f"  {k:24} {v}")

    # --- by field --------------------------------------------------------
    by_field = (
        summary.groupby("field")
        .apply(lambda g: pd.Series({
            "periods": len(g),
            "revised": int(g["revised"].sum()),
            "revised_pct": round(g["revised"].mean() * 100, 1),
            "median_abs_pct": round(g.loc[g["revised"], "total_pct_change"].abs().median(), 2),
        }), include_groups=False)
        .sort_values("revised_pct", ascending=False)
    )
    print("\n=== BY FIELD ===")
    print(by_field.to_string())
    by_field.to_csv(OUT / "by_field.csv")

    # --- by period type --------------------------------------------------
    by_type = (
        summary.groupby("period_type")
        .apply(lambda g: pd.Series({
            "periods": len(g),
            "revised_pct": round(g["revised"].mean() * 100, 1),
        }), include_groups=False)
        .sort_values("periods", ascending=False)
    )
    print("\n=== BY PERIOD TYPE ===")
    print(by_type.to_string())
    by_type.to_csv(OUT / "by_period_type.csv")

    # --- by company ------------------------------------------------------
    by_company = (
        summary.groupby("ticker")
        .apply(lambda g: pd.Series({
            "periods": len(g),
            "revised": int(g["revised"].sum()),
            "revised_pct": round(g["revised"].mean() * 100, 1),
        }), include_groups=False)
        .sort_values("revised_pct", ascending=False)
    )
    by_company.to_csv(OUT / "by_company.csv")
    print("\n=== MOST REVISED COMPANIES ===")
    print(by_company.head(12).to_string())
    print("\n=== LEAST REVISED COMPANIES ===")
    print(by_company[by_company["periods"] >= 20].tail(8).to_string())

    # --- largest single revisions ---------------------------------------
    big = summary[summary["revised"]].copy()
    big = big[big["first_value"].abs() > 1e8]  # ignore rounding on tiny bases
    big["abs_pct"] = big["total_pct_change"].abs()
    top = big.nlargest(20, "abs_pct")[
        ["ticker", "field", "period_type", "period_end", "first_value",
         "final_value", "total_pct_change", "settle_days"]
    ]
    top.to_csv(OUT / "largest_revisions.csv", index=False)
    print("\n=== LARGEST REVISIONS (base > $100M) ===")
    print(top.to_string(index=False))

    (OUT / "headline.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    print(f"\nwrote {len(list(OUT.iterdir()))} files to {OUT}")


if __name__ == "__main__":
    main()
