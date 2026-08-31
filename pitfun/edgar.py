"""HTTP client for the SEC EDGAR XBRL APIs.

SEC asks for two things from automated clients: a User-Agent that identifies
who is running the job, and no more than 10 requests per second. Both are
enforced here rather than left to the caller to remember.

Set SEC_UA before running, e.g.

    export SEC_UA="Jane Doe jane@example.com"
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

import requests

BASE = "https://data.sec.gov"
WWW = "https://www.sec.gov"

# SEC publishes 10 req/s as the ceiling. Sitting under it costs almost nothing
# and keeps a long backfill from being throttled halfway through.
MAX_REQUESTS_PER_SECOND = 8.0

CACHE_DIR = Path(os.environ.get("PITFUN_CACHE", Path(__file__).resolve().parent.parent / "data" / "cache"))


class RateLimiter:
    """Token bucket shared across threads."""

    def __init__(self, rate: float) -> None:
        self._min_interval = 1.0 / rate
        self._lock = threading.Lock()
        self._next_at = 0.0

    def acquire(self) -> None:
        with self._lock:
            now = time.monotonic()
            wait = self._next_at - now
            if wait > 0:
                time.sleep(wait)
                now = time.monotonic()
            self._next_at = now + self._min_interval


class EdgarClient:
    def __init__(self, user_agent: str | None = None, cache_dir: Path | None = None) -> None:
        ua = user_agent or os.environ.get("SEC_UA")
        if not ua:
            raise RuntimeError(
                "Set SEC_UA to a contact string before calling EDGAR, "
                'e.g. SEC_UA="Jane Doe jane@example.com". '
                "SEC blocks clients that do not identify themselves."
            )
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": ua, "Accept-Encoding": "gzip, deflate"})
        self.limiter = RateLimiter(MAX_REQUESTS_PER_SECOND)
        self.cache_dir = Path(cache_dir) if cache_dir else CACHE_DIR
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.stats = {"hits": 0, "misses": 0}

    # -- internals ---------------------------------------------------------

    def _cache_path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def _write_cache(self, path: Path, text: str) -> None:
        """Write via a temp file so an interrupted run cannot leave a half-written
        entry that poisons the next one."""
        tmp = path.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)

    def _get_json(self, url: str, cache_key: str, host: str) -> Any:
        path = self._cache_path(cache_key)
        if path.exists():
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
                self.stats["hits"] += 1
                return value
            except (json.JSONDecodeError, UnicodeDecodeError):
                # Truncated by an earlier interrupted run. Drop it and refetch.
                self.stats["corrupt"] = self.stats.get("corrupt", 0) + 1
                path.unlink(missing_ok=True)

        self.stats["misses"] += 1
        last_error: Exception | None = None
        for attempt in range(4):
            self.limiter.acquire()
            try:
                resp = self.session.get(url, headers={"Host": host}, timeout=30)
            except requests.RequestException as exc:  # transient network fault
                last_error = exc
                time.sleep(1.5 * (attempt + 1))
                continue

            if resp.status_code == 404:
                self._write_cache(path, "null")
                return None
            if resp.status_code in (429, 503):
                time.sleep(2.0 * (attempt + 1))
                continue
            if resp.ok:
                self._write_cache(path, resp.text)
                return resp.json()
            last_error = RuntimeError(f"{resp.status_code} for {url}")
            break

        raise RuntimeError(f"EDGAR request failed for {url}: {last_error}")

    # -- endpoints ---------------------------------------------------------

    def ticker_map(self) -> dict[str, dict]:
        """Ticker -> {cik, title}. One file, updated daily by SEC."""
        raw = self._get_json(f"{WWW}/files/company_tickers.json", "company_tickers", "www.sec.gov")
        out: dict[str, dict] = {}
        for row in raw.values():
            out[row["ticker"].upper()] = {"cik": int(row["cik_str"]), "title": row["title"]}
        return out

    def company_concept(self, cik: int, concept: str, taxonomy: str = "us-gaap") -> dict | None:
        """Every reported value for one concept, across every filing."""
        cik10 = f"CIK{cik:010d}"
        return self._get_json(
            f"{BASE}/api/xbrl/companyconcept/{cik10}/{taxonomy}/{concept}.json",
            f"concept_{cik10}_{taxonomy}_{concept}",
            "data.sec.gov",
        )

    def company_facts(self, cik: int) -> dict | None:
        cik10 = f"CIK{cik:010d}"
        return self._get_json(
            f"{BASE}/api/xbrl/companyfacts/{cik10}.json", f"facts_{cik10}", "data.sec.gov"
        )
