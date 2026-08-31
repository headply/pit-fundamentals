"""MCP server exposing the point-in-time fundamentals panel.

Speaks JSON-RPC 2.0 over stdio. No SDK dependency, so it runs anywhere Python
and pandas are installed.

The reason this exists: an assistant asked "what were Ford's 2013 earnings"
will happily read the restated figure and present it as what was known at the
time. These tools make the distinction explicit. `fundamentals_as_of` refuses
to see anything filed after the date you ask about.

Register with Claude Code:

    claude mcp add pit-fundamentals -- python /abs/path/to/mcp_server.py

Or in claude_desktop_config.json:

    {"mcpServers": {"pit-fundamentals": {
        "command": "python", "args": ["/abs/path/to/mcp_server.py"]}}}
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from pitfun.panel import as_of, latest  # noqa: E402

PROTOCOL_VERSION = "2024-11-05"
FACTS_PATH = ROOT / "out" / "facts.csv.gz"

_FACTS: pd.DataFrame | None = None


def facts() -> pd.DataFrame:
    """Loaded once, on first use, so startup stays fast."""
    global _FACTS
    if _FACTS is None:
        if not FACTS_PATH.exists():
            raise RuntimeError(
                f"{FACTS_PATH.name} not found. Run `python study.py` first to build the panel."
            )
        df = pd.read_csv(FACTS_PATH, parse_dates=["period_start", "period_end", "filed"])
        _FACTS = df
    return _FACTS


def _fmt(v: float) -> str:
    if pd.isna(v):
        return "n/a"
    for unit, size in (("bn", 1e9), ("m", 1e6), ("k", 1e3)):
        if abs(v) >= size:
            return f"${v/size:,.2f}{unit}"
    return f"${v:,.0f}"


# ---------------------------------------------------------------- tools ----

TOOLS = [
    {
        "name": "fundamentals_as_of",
        "description": (
            "What the fundamentals panel said on a given past date. Only filings "
            "made on or before knowledge_date are visible, so the answer contains "
            "no information that was unavailable at the time. Use this for anything "
            "backward-looking; use latest_fundamentals for current reporting."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "e.g. F, AAPL, GE"},
                "knowledge_date": {"type": "string", "description": "YYYY-MM-DD"},
                "field": {
                    "type": "string",
                    "description": "revenue, net_income, operating_income, assets, equity, cash",
                },
                "limit": {"type": "integer", "description": "max periods, default 8"},
            },
            "required": ["ticker", "knowledge_date", "field"],
        },
    },
    {
        "name": "revision_history",
        "description": (
            "Every value a company ever filed for one period, in filing order. "
            "Shows whether a figure was later restated, when, and by how much."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string"},
                "field": {"type": "string"},
                "period_end": {"type": "string", "description": "YYYY-MM-DD"},
            },
            "required": ["ticker", "field"],
        },
    },
    {
        "name": "largest_revisions",
        "description": (
            "Periods whose reported value moved most between first filing and "
            "latest filing, across the whole panel. Useful for finding where a "
            "restated dataset would mislead a backtest."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "field": {"type": "string", "description": "optional filter"},
                "min_abs_pct": {"type": "number", "description": "default 10"},
                "limit": {"type": "integer", "description": "default 15"},
            },
        },
    },
]


def tool_fundamentals_as_of(ticker: str, knowledge_date: str, field: str, limit: int = 8) -> str:
    df = facts()
    sub = df[(df["ticker"] == ticker.upper()) & (df["field"] == field)]
    if sub.empty:
        return f"No {field} facts for {ticker.upper()} in the panel."

    pit = as_of(sub, knowledge_date)
    if pit.empty:
        return f"Nothing had been filed for {ticker.upper()} {field} as of {knowledge_date}."

    pit = pit.sort_values("period_end", ascending=False).head(limit)
    now = latest(sub).set_index(["period_start", "period_end"])["value"].to_dict()

    lines = [
        f"{ticker.upper()} {field} | as known on {knowledge_date}",
        f"{'period':>12}  {'type':<9} {'known then':>14} {'restated now':>14}  filed",
    ]
    disagreements = 0
    for _, r in pit.iterrows():
        cur = now.get((r["period_start"], r["period_end"]))
        differs = cur is not None and cur != r["value"]
        disagreements += differs
        flag = "  <-- restated since" if differs else ""
        lines.append(
            f"{r['period_end'].date()!s:>12}  {r['period_type']:<9} "
            f"{_fmt(r['value']):>14} {_fmt(cur):>14}  {r['filed'].date()}{flag}"
        )
    if disagreements:
        lines.append(
            f"\n{disagreements} of {len(pit)} periods read differently today than they did "
            f"on {knowledge_date}. Using today's values for a decision dated "
            f"{knowledge_date} would be lookahead bias."
        )
    return "\n".join(lines)


def tool_revision_history(ticker: str, field: str, period_end: str | None = None) -> str:
    df = facts()
    sub = df[(df["ticker"] == ticker.upper()) & (df["field"] == field)]
    if period_end:
        sub = sub[sub["period_end"] == pd.Timestamp(period_end)]
    if sub.empty:
        return f"No matching facts for {ticker.upper()} {field}."

    out = []
    for (ps, pe), g in sub.groupby(["period_start", "period_end"]):
        g = g.sort_values("filed")
        if g["value"].nunique() < 2 and period_end is None:
            continue  # only show periods that actually changed
        span = f"{ps.date()} to {pe.date()}" if pd.notna(ps) else f"as at {pe.date()}"
        out.append(f"\n{ticker.upper()} {field}  [{span}]")
        prev = None
        for _, r in g.iterrows():
            mark = ""
            if prev is not None and r["value"] != prev:
                pct = (r["value"] - prev) / abs(prev) * 100 if prev else float("nan")
                mark = f"   CHANGED {pct:+.1f}%"
            out.append(f"  filed {r['filed'].date()}  {r['form']:<6} {_fmt(r['value']):>14}{mark}")
            prev = r["value"]
    if not out:
        return f"{ticker.upper()} {field}: no period was ever revised."
    return "\n".join(out)


def tool_largest_revisions(field: str | None = None, min_abs_pct: float = 10.0, limit: int = 15) -> str:
    df = facts()
    if field:
        df = df[df["field"] == field]
    key = ["ticker", "field", "period_start", "period_end"]
    g = df.sort_values("filed").groupby(key, dropna=False)["value"]
    agg = g.agg(["first", "last", "nunique"]).reset_index()
    agg = agg[(agg["nunique"] > 1) & (agg["first"].abs() > 1e8)]
    agg["pct"] = (agg["last"] - agg["first"]) / agg["first"].abs() * 100
    agg = agg[agg["pct"].abs() >= min_abs_pct].reindex(
        agg["pct"].abs().sort_values(ascending=False).index
    ).head(limit)

    if agg.empty:
        return "No revisions matched."
    lines = [f"{'ticker':<7}{'field':<18}{'period':<12}{'first':>14}{'latest':>14}{'change':>10}"]
    for _, r in agg.iterrows():
        lines.append(
            f"{r['ticker']:<7}{r['field']:<18}{r['period_end'].date()!s:<12}"
            f"{_fmt(r['first']):>14}{_fmt(r['last']):>14}{r['pct']:>9.1f}%"
        )
    return "\n".join(lines)


DISPATCH = {
    "fundamentals_as_of": tool_fundamentals_as_of,
    "revision_history": tool_revision_history,
    "largest_revisions": tool_largest_revisions,
}


# ------------------------------------------------------------- protocol ----

def handle(msg: dict) -> dict | None:
    method = msg.get("method")
    mid = msg.get("id")

    if method == "initialize":
        return {
            "jsonrpc": "2.0", "id": mid,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "pit-fundamentals", "version": "0.1.0"},
            },
        }

    if method in ("notifications/initialized", "initialized"):
        return None  # notification, no reply

    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}

    if method == "tools/call":
        params = msg.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}
        fn = DISPATCH.get(name)
        if fn is None:
            return {"jsonrpc": "2.0", "id": mid,
                    "error": {"code": -32602, "message": f"unknown tool {name!r}"}}
        try:
            text = fn(**args)
            is_error = False
        except Exception as exc:
            text = f"{type(exc).__name__}: {exc}"
            is_error = True
        return {"jsonrpc": "2.0", "id": mid,
                "result": {"content": [{"type": "text", "text": text}], "isError": is_error}}

    if mid is None:
        return None  # unknown notification
    return {"jsonrpc": "2.0", "id": mid,
            "error": {"code": -32601, "message": f"method not found: {method}"}}


def main() -> None:
    # MCP is UTF-8 over stdio. Windows consoles default to cp1252, which
    # corrupts any non-ASCII byte on the way out.
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        reply = handle(msg)
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
