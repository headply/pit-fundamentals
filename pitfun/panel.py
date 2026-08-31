"""Bitemporal fundamentals panel.

Every fact carries two dates:

  period_end     what span of business the number describes
  filed          when the number became public

Holding both is the whole point. `as_of(d)` answers "what would this table have
said on date d", which is the only question a backtest may ask. `latest()`
answers "what does the company say now", which is the right answer for
reporting and the wrong one for research.
"""

from __future__ import annotations

from datetime import date
from typing import Iterable

import pandas as pd

from .concepts import FIELD_TAGS, INSTANT_FIELDS, tags_for
from .edgar import EdgarClient

FACT_COLUMNS = [
    "cik", "ticker", "field", "tag", "unit",
    "period_start", "period_end", "period_days", "period_type",
    "value", "filed", "accn", "form", "fy", "fp",
]


def _period_type(start, end) -> tuple[float | None, str]:
    if start is None or pd.isna(start):
        return None, "instant"
    days = (end - start).days
    if days <= 100:
        return days, "quarter"
    if days <= 200:
        return days, "half"
    if days <= 290:
        return days, "three_quarters"
    return days, "annual"


def _rows_from_units(
    units: dict, cik: int, ticker: str, field: str, tag: str
) -> list[dict]:
    rows = []
    for unit, facts in units.items():
        for f in facts:
            start = pd.to_datetime(f.get("start")) if f.get("start") else None
            end = pd.to_datetime(f["end"])
            days, ptype = _period_type(start, end)
            rows.append({
                "cik": cik,
                "ticker": ticker,
                "field": field,
                "tag": tag,
                "unit": unit,
                "period_start": start,
                "period_end": end,
                "period_days": days,
                "period_type": ptype,
                "value": f["val"],
                "filed": pd.to_datetime(f["filed"]),
                "accn": f["accn"],
                "form": f.get("form"),
                "fy": f.get("fy"),
                "fp": f.get("fp"),
            })
    return rows


def fetch_facts(
    client: EdgarClient,
    ticker: str,
    cik: int,
    fields: Iterable[str] | None = None,
) -> pd.DataFrame:
    """Pull every reported value for the requested canonical fields.

    Reads from `companyfacts`, not `companyconcept`. The per-concept endpoint
    returns HTTP 200 with an empty array for some companies even when the facts
    exist: Coca-Cola's NetIncomeLoss comes back empty there while companyfacts
    holds 233 values for the same tag. Because the response is a valid 200 with
    a well-formed body, a pipeline built on companyconcept loses those companies
    without raising anything. companyfacts is also one request per company
    instead of one per tag.
    """
    fields = list(fields) if fields else list(FIELD_TAGS)
    payload = client.company_facts(cik)
    if not payload:
        return pd.DataFrame(columns=FACT_COLUMNS)

    gaap = payload.get("facts", {}).get("us-gaap", {})
    rows: list[dict] = []
    for field in fields:
        for tag in tags_for(field):
            entry = gaap.get(tag)
            if not entry:
                continue
            rows.extend(_rows_from_units(entry.get("units", {}), cik, ticker, field, tag))

    if not rows:
        return pd.DataFrame(columns=FACT_COLUMNS)

    df = pd.DataFrame(rows)
    # The same accession can restate the identical figure in several contexts.
    # Those are duplicates, not revisions.
    df = df.drop_duplicates(
        subset=["cik", "field", "tag", "unit", "period_start", "period_end", "accn", "value"]
    )
    return df.sort_values(["field", "period_end", "filed"]).reset_index(drop=True)


def resolve_tags(df: pd.DataFrame) -> pd.DataFrame:
    """Collapse each field's tag priority list down to one series.

    A company that moved from `Revenues` to
    `RevenueFromContractWithCustomerExcludingAssessedTax` reports both for a
    while. For each period we keep only the highest-priority tag that covers
    it, so the output has one value per period per field.
    """
    if df.empty:
        return df

    priority = {
        (field, tag): rank
        for field, tags in FIELD_TAGS.items()
        for rank, tag in enumerate(tags)
    }
    out = df.copy()
    out["_rank"] = [priority.get((f, t), 99) for f, t in zip(out["field"], out["tag"])]

    key = ["cik", "field", "unit", "period_start", "period_end"]
    best = out.groupby(key, dropna=False)["_rank"].transform("min")
    out = out[out["_rank"] == best].drop(columns="_rank")
    return out.reset_index(drop=True)


def as_of(df: pd.DataFrame, knowledge_date: str | date | pd.Timestamp) -> pd.DataFrame:
    """The panel as it stood on `knowledge_date`.

    Drops everything filed later, then keeps the most recent filing for each
    period. This is the view a backtest is allowed to see.
    """
    kd = pd.Timestamp(knowledge_date)
    visible = df[df["filed"] <= kd]
    if visible.empty:
        return visible.copy()
    key = ["cik", "field", "unit", "period_start", "period_end"]
    idx = visible.sort_values(["filed", "accn"]).groupby(key, dropna=False).tail(1).index
    return visible.loc[idx].sort_values(["ticker", "field", "period_end"]).reset_index(drop=True)


def latest(df: pd.DataFrame) -> pd.DataFrame:
    """The panel as the company describes it today, restatements included.

    This is what a pipeline produces when it forgets that `filed` exists.
    """
    if df.empty:
        return df.copy()
    key = ["cik", "field", "unit", "period_start", "period_end"]
    idx = df.sort_values(["filed", "accn"]).groupby(key, dropna=False).tail(1).index
    return df.loc[idx].sort_values(["ticker", "field", "period_end"]).reset_index(drop=True)


def first_reported(df: pd.DataFrame) -> pd.DataFrame:
    """The value each period carried when it was first published."""
    if df.empty:
        return df.copy()
    key = ["cik", "field", "unit", "period_start", "period_end"]
    idx = df.sort_values(["filed", "accn"]).groupby(key, dropna=False).head(1).index
    return df.loc[idx].sort_values(["ticker", "field", "period_end"]).reset_index(drop=True)
