"""Tests for the point-in-time logic.

The fixture encodes the case that matters: a period first reported at one
value, re-reported unchanged, then revised upward two years later.
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pitfun.panel import as_of, first_reported, latest, resolve_tags
from pitfun.revisions import period_summary, revision_events


def row(**kw):
    base = dict(
        cik=1, ticker="TEST", field="net_income", tag="NetIncomeLoss", unit="USD",
        period_start=pd.Timestamp("2020-01-01"), period_end=pd.Timestamp("2020-12-31"),
        period_days=365, period_type="annual", value=100, filed=pd.Timestamp("2021-02-01"),
        accn="a-1", form="10-K", fy=2020, fp="FY",
    )
    base.update(kw)
    return base


@pytest.fixture
def facts():
    return pd.DataFrame([
        row(value=100, filed=pd.Timestamp("2021-02-01"), accn="a-1"),   # first report
        row(value=100, filed=pd.Timestamp("2022-02-01"), accn="a-2"),   # re-report, unchanged
        row(value=130, filed=pd.Timestamp("2023-02-01"), accn="a-3"),   # revision
    ])


def test_as_of_hides_the_future(facts):
    """A date before the revision must not see the revised value."""
    got = as_of(facts, "2022-06-30")
    assert len(got) == 1
    assert got.iloc[0]["value"] == 100


def test_as_of_before_first_filing_is_empty(facts):
    assert as_of(facts, "2020-12-31").empty


def test_as_of_after_revision_sees_it(facts):
    assert as_of(facts, "2023-06-30").iloc[0]["value"] == 130


def test_as_of_on_the_filing_date_is_inclusive(facts):
    assert as_of(facts, "2023-02-01").iloc[0]["value"] == 130


def test_latest_and_first_disagree(facts):
    assert latest(facts).iloc[0]["value"] == 130
    assert first_reported(facts).iloc[0]["value"] == 100


def test_revision_events_ignores_unchanged_refiling(facts):
    ev = revision_events(facts)
    assert len(ev) == 1, "the unchanged re-report is not a revision"
    assert ev.iloc[0]["prev_value"] == 100
    assert ev.iloc[0]["value"] == 130
    assert ev.iloc[0]["lag_days"] == 365


def test_period_summary_counts_filings_not_values(facts):
    s = period_summary(facts).iloc[0]
    assert s["n_filings"] == 3
    assert s["n_distinct_values"] == 2
    assert bool(s["revised"]) is True
    assert s["total_pct_change"] == pytest.approx(30.0)


def test_sign_flip_is_flagged():
    df = pd.DataFrame([
        row(value=500, filed=pd.Timestamp("2021-02-01"), accn="a-1"),
        row(value=-200, filed=pd.Timestamp("2022-02-01"), accn="a-2"),
    ])
    assert bool(revision_events(df).iloc[0]["sign_flip"]) is True


def test_separate_periods_are_not_revisions():
    """Q3 and Q4 of the same year are different facts, not a revision."""
    df = pd.DataFrame([
        row(period_start=pd.Timestamp("2020-07-01"), period_end=pd.Timestamp("2020-09-30"),
            value=10, accn="a-1"),
        row(period_start=pd.Timestamp("2020-10-01"), period_end=pd.Timestamp("2020-12-31"),
            value=20, accn="a-2"),
    ])
    assert revision_events(df).empty


def test_ytd_and_quarterly_do_not_collide():
    """Same end date, different span. Grouping on end alone would merge them."""
    df = pd.DataFrame([
        row(period_start=pd.Timestamp("2020-10-01"), period_end=pd.Timestamp("2020-12-31"),
            value=25, accn="q", period_type="quarter"),
        row(period_start=pd.Timestamp("2020-01-01"), period_end=pd.Timestamp("2020-12-31"),
            value=100, accn="y", period_type="annual"),
    ])
    assert revision_events(df).empty
    assert len(period_summary(df)) == 2


def test_resolve_tags_prefers_higher_priority_tag():
    """When a company reports a period under two tags, keep the preferred one."""
    df = pd.DataFrame([
        row(field="revenue", tag="Revenues", value=900, accn="a-1"),
        row(field="revenue", tag="RevenueFromContractWithCustomerExcludingAssessedTax",
            value=910, accn="a-1"),
    ])
    out = resolve_tags(df)
    assert len(out) == 1
    assert out.iloc[0]["tag"] == "RevenueFromContractWithCustomerExcludingAssessedTax"


def test_instant_facts_have_no_start():
    df = pd.DataFrame([
        row(field="assets", tag="Assets", period_start=None, period_days=None,
            period_type="instant", value=5000, accn="a-1"),
        row(field="assets", tag="Assets", period_start=None, period_days=None,
            period_type="instant", value=5100, accn="a-2",
            filed=pd.Timestamp("2022-02-01")),
    ])
    ev = revision_events(df)
    assert len(ev) == 1
    assert ev.iloc[0]["value"] == 5100


def test_revision_events_carry_both_accession_numbers(facts):
    """Each revision names the filing that stated the old value and the one that
    stated the new value, so the change can be traced to two dated documents."""
    ev = revision_events(facts)
    assert ev.iloc[0]["prev_accn"] == "a-2", "the last filing that still stated 100"
    assert ev.iloc[0]["accn"] == "a-3", "the filing that stated 130"
