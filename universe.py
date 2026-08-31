"""Study universe: 100 large US companies across all eleven GICS sectors.

Chosen for size and sector spread, not for whether they restate. Picking names
after seeing their revision history would manufacture the result.
"""

UNIVERSE = [
    # Information technology
    "AAPL", "MSFT", "NVDA", "AVGO", "ORCL", "CRM", "AMD", "INTC", "CSCO", "ACN",
    "TXN", "QCOM", "IBM", "ADBE", "NOW", "AMAT", "MU", "LRCX", "ADI", "INTU",
    # Communication services
    "GOOGL", "META", "NFLX", "DIS", "CMCSA", "T", "VZ", "TMUS", "EA", "WBD",
    # Consumer discretionary
    "AMZN", "TSLA", "HD", "MCD", "NKE", "SBUX", "LOW", "TJX", "F", "GM",
    # Consumer staples
    "WMT", "PG", "KO", "PEP", "COST", "PM", "MO", "MDLZ", "CL", "KMB",
    # Health care
    "UNH", "JNJ", "LLY", "ABBV", "MRK", "PFE", "TMO", "ABT", "AMGN", "CVS",
    # Financials
    "BRK-B", "JPM", "BAC", "WFC", "GS", "MS", "C", "AXP", "BLK", "SCHW",
    # Industrials
    "GE", "CAT", "BA", "HON", "UNP", "RTX", "LMT", "DE", "UPS", "MMM",
    # Energy
    "XOM", "CVX", "COP", "SLB", "EOG", "PSX", "MPC", "VLO",
    # Utilities
    "NEE", "DUK", "SO", "D",
    # Real estate
    "AMT", "PLD", "SPG", "O",
    # Materials
    "LIN", "SHW", "APD", "NEM",
]

FIELDS = ["revenue", "net_income", "operating_income", "assets", "equity", "cash"]

# SEC's ticker file maps a symbol to the CIK filing under it *now*. After a
# holding-company reorganisation the current registrant is a new CIK with no
# history, and the history stays under the predecessor, which is often renamed.
# Both traps show up in a 100-name large-cap list:
#
#   XOM -> 2115436 "Exxon Mobil Corporation"    4 NetIncomeLoss facts, 2026 only
#          34088   "Exxon Mobil Corporation"  229 facts, 2009-2026
#   BLK -> 2012383 "BlackRock, Inc."            31 facts, 2024-2026
#          1364742 "BLACKROCK FINANCE, INC."   279 facts, 2009-2024
#
# Note the second case: matching on company name would pick the wrong CIK, since
# the entity holding the history was renamed. Only the CIK lineage is reliable.
CIK_OVERRIDES = {
    "XOM": 34088,
    "BLK": 1364742,
}

# Minimum distinct filing years before a company is treated as suspect. Tuned to
# catch reorganisations without flagging genuinely young listings.
MIN_FILING_YEARS = 5
