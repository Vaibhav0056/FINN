"""Market desk with deterministic agents sharing one bounded evidence snapshot."""
from __future__ import annotations

from datetime import datetime, time, timedelta
from threading import Lock
from time import monotonic

from fastapi import APIRouter
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError

from . import snapshot
from .database import read_session_run
from .fiscal import IST, is_trading_day, prev_trading_day, to_ist
from .models import Company, Enrichment, Filing, Price, ThesisStatus
from .sources import market_quotes

router = APIRouter()
PORTFOLIO_TTL = 120
_portfolio_lock = Lock()
_portfolio_cache = None


def portfolio_agent(s, now: datetime) -> list[dict]:
    bars = select(Price.symbol, Price.date, Price.close, Price.adj_close, func.row_number().over(
        partition_by=Price.symbol, order_by=Price.date.desc()).label("rank")).where(
        Price.symbol.in_(select(Company.yahoo_symbol).where(Company.is_portfolio.is_(True))),
        Price.date >= now.date() - timedelta(days=30), Price.close > 0, Price.date <= now.date()
    ).subquery()
    px = {1: {}, 2: {}}
    for row in s.execute(select(bars).where(bars.c.rank <= 2)):
        px[row.rank][row.symbol] = row
    states = select(ThesisStatus.company_id, ThesisStatus.status, ThesisStatus.reason, ThesisStatus.at,
                    func.row_number().over(partition_by=ThesisStatus.company_id,
                                           order_by=(ThesisStatus.at.desc(), ThesisStatus.id.desc())).label("rank")
                    ).subquery()
    out = []
    rows = s.execute(select(Company, states.c.status, states.c.reason, states.c.at).outerjoin(
        states, (states.c.company_id == Company.id) & (states.c.rank == 1)).where(
        Company.is_portfolio.is_(True)).order_by(Company.nse_symbol))
    for company, status, reason, status_at in rows:
        current = px[1].get(company.yahoo_symbol)
        prior = px[2].get(company.yahoo_symbol)
        change = (100 * (current.adj_close / prior.adj_close - 1)
                  if current and prior and current.adj_close and prior.adj_close else None)
        out.append({"symbol": company.nse_symbol, "name": company.name, "close": current.close if current else None,
                    "as_of": current.date.isoformat() if current else None,
                    "day_pct": round(change, 2) if change is not None else None,
                    "previous_session": prior.date.isoformat() if prior else None,
                    "status": status or "intact", "reason": reason,
                    "status_at": to_ist(status_at).isoformat() if status_at else None})
    return out


def disclosures_agent(s, now: datetime) -> list[dict]:
    rows = s.execute(select(Filing.id, Company.nse_symbol, Filing.subject, Filing.exchange, Filing.filed_at,
                            Enrichment.bucket, Enrichment.headline, Enrichment.reviewed_at)
                     .join(Company, Company.id == Filing.company_id)
                     .outerjoin(Enrichment, Enrichment.filing_id == Filing.id)
                     .where(Company.is_portfolio.is_(True), Filing.status != "duplicate",
                            Filing.filed_at >= now - timedelta(days=7), Filing.filed_at <= now)
                     .order_by(Filing.filed_at.desc(), Filing.id.desc()).limit(20))
    return [{"id": row.id, "symbol": row.nse_symbol, "headline": row.headline or row.subject,
             "source": row.exchange, "as_of": to_ist(row.filed_at), "bucket": row.bucket,
             "reviewed": row.reviewed_at is not None} for row in rows]


def decision_agent(holdings: list[dict], filings: list[dict], quotes: list[dict], now: datetime) -> list[dict]:
    """Prioritize review using disclosed rules. Historical data cannot trigger price signals."""
    last = now.date() if is_trading_day(now.date()) and now.time() >= time(15, 30) else prev_trading_day(now.date())
    previous = prev_trading_day(last).isoformat()
    index = next((q for q in quotes if q["name"] == "NIFTY 50" and q["state"] == "recent"), None)
    attention = {}
    for f in filings:
        if f["bucket"] == "attention" and not f["reviewed"]:
            attention.setdefault(f["symbol"], f)
    signals = []
    if index and abs(index["change_pct"]) >= 1:
        signals.append({"priority": 2, "label": "Check market exposure", "symbol": "NIFTY 50",
                        "reason": f'{index["change_pct"]:+.2f}% versus prior close · {index["source"]}',
                        "href": "#holdings"})
    for h in holdings:
        symbol = h["symbol"]
        href = f"#holding/{symbol}"
        status_at = datetime.fromisoformat(h["status_at"]) if h.get("status_at") else None
        current_status = status_at is not None and now - status_at <= timedelta(days=30)
        if current_status and h["status"] in ("at_risk", "watch"):
            signals.append({"priority": 0 if h["status"] == "at_risk" else 3, "label": "Review thesis",
                            "symbol": symbol, "reason": h["reason"] or "The latest thesis assessment flagged this holding.",
                            "href": href})
        f = attention.get(symbol)
        if f:
            signals.append({"priority": 1, "label": "Read filing", "symbol": symbol,
                            "reason": f["headline"], "href": f'#card/{f["id"]}'})
        move = h["day_pct"]
        if (h["as_of"] == last.isoformat() and h["previous_session"] == previous
                and move is not None and abs(move) >= 3):
            signals.append({"priority": 4, "label": "Investigate price move", "symbol": symbol,
                            "reason": f"{move:+.2f}% across the two most recent completed sessions",
                            "href": href})
    return sorted(signals, key=lambda signal: signal["priority"])[:12]


def _portfolio(now: datetime) -> tuple[list, list]:
    global _portfolio_cache
    with _portfolio_lock:
        if _portfolio_cache and monotonic() < _portfolio_cache[0]:
            return _portfolio_cache[1]
        value = read_session_run(lambda s: (portfolio_agent(s, now), disclosures_agent(s, now)))
        _portfolio_cache = monotonic() + PORTFOLIO_TTL, value
        return value


@router.get("/api/v2/market-desk")
def market_desk():
    now = datetime.now(IST)
    demo = snapshot.forced()
    if not demo:
        try:
            holdings, filings = _portfolio(now)
        except DBAPIError:
            demo = True
    if demo:
        saved = snapshot.load() or {}
        holdings = [{**h, "as_of": None, "previous_session": None}
                    for h in saved.get("holdings", {}).get("holdings", [])]
        filings = []
    quotes = [] if snapshot.forced() else market_quotes.get(now)
    return {"holdings": holdings, "filings": filings, "quotes": quotes,
            "signals": decision_agent([] if demo else holdings, filings, quotes, now),
            "snapshot_at": (snapshot.load() or {}).get("generated_at") if demo else None,
            "session_open": market_quotes.market_open(now),
            "refresh_seconds": market_quotes.LIVE_TTL if market_quotes.market_open(now) else 300}
