"""Write data/demo_snapshot.json from the live database (see finn/snapshot.py).

    python scripts/export_snapshot.py          # export
    python scripts/export_snapshot.py --check  # validate an export without writing the bundled snapshot
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import logging  # noqa: E402

logging.disable(logging.INFO)
from fastapi.testclient import TestClient  # noqa: E402

import api  # noqa: E402
from finn.snapshot import PATH  # noqa: E402


def main(check: bool) -> int:
    c = TestClient(api.app)
    def get(path, **params):
        response = c.get(path, params=params)
        response.raise_for_status()
        if "X-FINN-Snapshot" in response.headers:
            raise RuntimeError(f"{path} returned saved demo data. A fresh export needs the database.")
        return response.json()

    holdings = get("/api/v2/holdings")
    snap = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "digest": {w: get("/digest", window=w) for w in ("24h", "3d", "7d", "30d")},
        "holdings": holdings,
        "holding_pages": {h["symbol"]: get(f"/api/v2/holdings/{h['symbol']}") for h in holdings["holdings"]},
        "alerts": get("/api/v2/alerts"),
        "catalysts": get("/api/v2/catalysts"),
        "research": {},
    }
    for sym in ["POLYCAB", "BAJFINANCE", "HAVELLS", "KEI", "ASTRAL"]:
        r = c.get(f"/api/v2/research/{sym}")
        if r.status_code == 404:
            continue
        r.raise_for_status()
        if "X-FINN-Snapshot" in r.headers:
            raise RuntimeError(f"{sym} research returned saved demo data.")
        snap["research"][sym] = r.json()
    body = json.dumps(snap, ensure_ascii=False, default=str).encode("utf-8")
    if not snap["holding_pages"] or len(body) >= 15_000_000:
        print(f"snapshot check failed ({len(snap['holding_pages'])} holdings, {len(body) / 1e6:.1f} MB)")
        return 1
    if not check:
        PATH.write_bytes(body)
    print(f"{'verified' if check else 'wrote'} snapshot ({len(body) / 1e6:.1f} MB), "
          f"{len(snap['holding_pages'])} holdings, {len(snap['alerts']['alerts'])} alerts, "
          f"research {sorted(snap['research'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main("--check" in sys.argv))
