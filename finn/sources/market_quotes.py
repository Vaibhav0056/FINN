"""Request a bounded snapshot of Indian benchmark indices."""
from __future__ import annotations

import logging
import math
from datetime import datetime, time, timedelta
from threading import Lock
from time import monotonic

from ..fiscal import IST, is_trading_day, prev_trading_day
from .common import PoliteHTTP
from .nse import REFERER

INDICES = {"NIFTY 50": "^NSEI", "NIFTY BANK": "^NSEBANK", "NIFTY IT": "^CNXIT"}
LIVE_TTL = 120
QUIET_TTL = 1800
_http = PoliteHTTP()
_lock = Lock()
_quotes: dict = {}
_next_fetch = 0.0
_fetch_slot = None
log = logging.getLogger(__name__)


def market_open(now: datetime) -> bool:
    return is_trading_day(now.date()) and time(9, 15) <= now.time() < time(15, 30)


def quote(name, value, previous, as_of: datetime, source: str) -> dict:
    last, close = float(value), float(previous)
    if not (math.isfinite(last) and math.isfinite(close) and last > 0 and close > 0):
        raise ValueError("invalid quote or previous close")
    return {"name": name, "last": round(last, 2), "change_pct": round(100 * (last / close - 1), 2),
            "as_of": as_of, "source": source}


def nse_quotes() -> dict:
    response = _http.get("https://www.nseindia.com/api/allIndices", referer=REFERER, timeout=5, attempts=1)
    response.raise_for_status()
    data = response.json()
    as_of = datetime.strptime(data["timestamp"], "%d-%b-%Y %H:%M").replace(tzinfo=IST)
    out = {}
    for row in data["data"]:
        name = row.get("index")
        if name in INDICES:
            try:
                out[name] = quote(name, row["last"], row["previousClose"], as_of, "NSE")
            except (KeyError, TypeError, ValueError):
                continue
    return out


def yahoo_quotes(names: list[str]) -> dict:
    import yfinance as yf

    frame = yf.download([INDICES[name] for name in names], period="5d", interval="5m",
                        auto_adjust=False, progress=False, timeout=5, threads=3)
    if frame.empty:
        return {}
    out = {}
    for name in names:
        key = ("Close", INDICES[name])
        if key not in frame:
            continue
        series = frame[key].dropna().tz_convert(IST)
        if series.empty:
            continue
        at = series.index[-1].to_pydatetime()
        earlier = series[series.index.date < at.date()]
        if not earlier.empty:
            try:
                out[name] = quote(name, series.iloc[-1], earlier.iloc[-1], at, "Yahoo Finance")
            except ValueError:
                continue
    return out


def latest_session(now: datetime):
    if not is_trading_day(now.date()) or now.time() < time(9, 15):
        return prev_trading_day(now.date())
    return now.date()


def quote_state(item: dict, now: datetime) -> str:
    stamp = item["as_of"]
    if stamp > now + timedelta(minutes=2) or stamp.date() != latest_session(now):
        return "stale"
    if market_open(now):
        return "recent" if now - stamp <= timedelta(minutes=20) else "stale"
    return "last session" if stamp.time() >= time(15, 15) else "stale"


def _fetch(now: datetime) -> dict:
    try:
        quotes = nse_quotes()
    except Exception as exc:
        log.info("NSE index quotes unavailable: %s", type(exc).__name__)
        quotes = {}
    missing = [name for name in INDICES if name not in quotes or quote_state(quotes[name], now) == "stale"]
    if missing:
        try:
            for name, item in yahoo_quotes(missing).items():
                if name not in quotes or item["as_of"] > quotes[name]["as_of"]:
                    quotes[name] = item
        except Exception as exc:
            log.info("Yahoo index quotes unavailable: %s", type(exc).__name__)
    return {name: item for name, item in quotes.items() if item["as_of"] <= now + timedelta(minutes=2)}


def get(now: datetime) -> list[dict]:
    """Single-flight refresh. Concurrent readers reuse the last usable snapshot."""
    global _next_fetch, _fetch_slot, _quotes
    slot = now.date(), market_open(now)
    if (monotonic() >= _next_fetch or slot != _fetch_slot) and _lock.acquire(blocking=False):
        try:
            if monotonic() >= _next_fetch or slot != _fetch_slot:
                incoming = _fetch(now)
                newer = {name: item for name, item in incoming.items()
                         if name not in _quotes or item["as_of"] >= _quotes[name]["as_of"]}
                _quotes = {**_quotes, **newer}
                _fetch_slot = slot
                _next_fetch = monotonic() + (LIVE_TTL if slot[1] else QUIET_TTL)
        finally:
            _lock.release()
    current = _quotes
    return [{**current[name], "state": quote_state(current[name], now)}
            for name in INDICES if name in current]
