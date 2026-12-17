"""Offline benchmark for market-desk queries and duplicate embedding work."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median, quantiles
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import event

from finn import database, market_desk
from finn.fiscal import IST, prev_trading_day
from finn.llm import router
from finn.models import Base, Company, Enrichment, Filing, Price, ThesisStatus
from finn.sources import market_quotes


def seed(now):
    previous = prev_trading_day(now.date())
    with database.session() as s:
        for i in range(20):
            symbol = f"STOCK{i:02}"
            company = Company(nse_symbol=symbol, name=f"Company {i}", yahoo_symbol=f"{symbol}.NS", is_portfolio=True)
            s.add(company)
            s.flush()
            traded = prev_trading_day(previous) if i == 1 else previous
            s.add_all([Price(company_id=company.id, symbol=company.yahoo_symbol, date=day, close=value, adj_close=value)
                       for day, value in [(prev_trading_day(traded), 100), (traded, 104 if i < 2 else 100)]])
            filing = Filing(company_id=company.id, exchange="BSE", exchange_id=symbol, content_hash=f"{i:064x}",
                            filed_at=now - timedelta(hours=1), subject=f"Disclosure from {symbol}", status="processed")
            s.add(filing)
            s.flush()
            if i == 0:
                s.add(Enrichment(filing_id=filing.id, type="results", bucket="attention"))
                s.add(ThesisStatus(company_id=company.id, filing_id=filing.id, status="watch", reason="Review margins"))


def desk_benchmark(now, selects):
    quotes = {name: market_quotes.quote(name, 102, 100, now, "NSE") for name in market_quotes.INDICES}
    with patch.object(market_quotes, "nse_quotes", return_value=quotes) as primary, \
            patch.object(market_quotes, "yahoo_quotes") as fallback:
        latencies = []
        for _ in range(100):
            started = perf_counter()
            holdings, filings = market_desk._portfolio(now)
            benchmarks = market_quotes.get(now)
            signals = market_desk.decision_agent(holdings, filings, benchmarks, now)
            payload = json.dumps({"holdings": holdings, "filings": filings, "quotes": benchmarks, "signals": signals},
                                 default=str, separators=(",", ":")).encode()
            latencies.append(1000 * (perf_counter() - started))
        actual = {(r["symbol"], r["label"]) for r in signals}
        expected = {("NIFTY 50", "Check market exposure"), ("STOCK00", "Review thesis"),
                    ("STOCK00", "Read filing"), ("STOCK00", "Investigate price move")}
        assert actual == expected and len(benchmarks) == 3
        assert primary.call_count == 1 and fallback.call_count == 0 and len(selects) == 3
        return {"requests": 100, "selects": len(selects), "upstream_requests": primary.call_count,
                "model_calls": 0, "correct_review_signals": len(actual), "unexpected_signals": 0,
                "index_coverage": "3/3", "payload_bytes": len(payload), "cold_ms": round(latencies[0], 2),
                "warm_p50_ms": round(median(latencies[1:]), 2),
                "warm_p95_ms": round(quantiles(latencies[1:], n=20)[-1], 2)}


def embeddings_benchmark(selects):
    fake_requests = []

    def embed_content(*, model, contents, config):
        inputs = [content.parts[0].text for content in contents]
        fake_requests.append(inputs)
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[float(text[-2:])] * 768) for text in inputs])

    inputs = [f"Portfolio disclosure number {i:02}" for i in range(30)] * 4
    with patch.object(router, "_client", SimpleNamespace(models=SimpleNamespace(embed_content=embed_content))):
        cold = router.embed(inputs)
        selects.clear()
        warm = router.embed(inputs)
    assert cold == warm and [v[0] for v in warm] == [float(i % 30) for i in range(120)]
    assert len(fake_requests) == 1 and len(fake_requests[0]) == 30 and len(selects) == 1
    return {"inputs": len(inputs), "matched_outputs": len(warm),
            "baseline_requests": (len(inputs) + 49) // 50, "requests": len(fake_requests),
            "baseline_texts_sent": len(inputs), "texts_sent": len(fake_requests[0]),
            "baseline_estimated_input_tokens": sum(len(text) for text in inputs) // 4,
            "estimated_input_tokens": sum(len(text) for text in fake_requests[0]) // 4,
            "warm_selects": len(selects)}


def main() -> None:
    now = datetime(2026, 12, 17, 11, 30, tzinfo=IST)
    with TemporaryDirectory() as temp:
        db = str(Path(temp) / "bench.sqlite").replace("\\", "/")
        with patch.object(database, "database_url", return_value=f"sqlite:///{db}"), \
                patch.object(market_desk, "_portfolio_cache", None), \
                patch.multiple(market_quotes, _quotes={}, _next_fetch=0.0, _fetch_slot=None):
            engine = database.engine()
            try:
                Base.metadata.create_all(engine)
                seed(now)
                selects = []

                @event.listens_for(engine, "before_cursor_execute")
                def count_queries(_conn, _cursor, statement, _params, _context, _many):
                    if statement.lstrip().upper().startswith("SELECT"):
                        selects.append(statement)

                result = {"desk": desk_benchmark(now, selects), "embeddings": embeddings_benchmark(selects)}
            finally:
                database.reset_engine()
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
