"""Canonical fields mapped to the XBRL tags companies actually use.

A pipeline that asks EDGAR for `Revenues` and nothing else comes back empty for
a large part of the market. Coca-Cola does not file `Revenues`; it files
`RevenueFromContractWithCustomerExcludingAssessedTax`. Exxon reports under
`RevenueFromContractWithCustomerIncludingAssessedTax` for recent years and
`Revenues` for older ones.

Each canonical field lists its tags in priority order. Resolution picks the
first tag that covers a given period, so a company that switched tags in 2018
still produces one continuous series.
"""

from __future__ import annotations

# Ordered most-specific to most-general. Order matters: the first tag that
# reports a period wins that period.
FIELD_TAGS: dict[str, list[str]] = {
    "revenue": [
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "Revenues",
        "SalesRevenueNet",
        "SalesRevenueGoodsNet",
        "SalesRevenueServicesNet",
    ],
    "net_income": [
        "NetIncomeLoss",
        "ProfitLoss",
        "NetIncomeLossAvailableToCommonStockholdersBasic",
    ],
    "operating_income": [
        "OperatingIncomeLoss",
    ],
    "assets": [
        "Assets",
    ],
    "liabilities": [
        "Liabilities",
    ],
    "equity": [
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ],
    "cash": [
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
    ],
    "shares_outstanding": [
        "CommonStockSharesOutstanding",
        "EntityCommonStockSharesOutstanding",
    ],
}

# Fields measured at an instant (balance sheet) rather than over a span
# (income statement). Instant facts have no `start` in the EDGAR payload.
INSTANT_FIELDS = {"assets", "liabilities", "equity", "cash", "shares_outstanding"}

ALL_TAGS: list[str] = [t for tags in FIELD_TAGS.values() for t in tags]


def tags_for(field: str) -> list[str]:
    if field not in FIELD_TAGS:
        raise KeyError(f"unknown field {field!r}; known: {sorted(FIELD_TAGS)}")
    return FIELD_TAGS[field]
