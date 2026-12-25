"""Download the price history of every market saved at 49-51c, to see which prices are fake.

Run from the project folder:   python -m small_market_test.check_placeholders

It only reads the two databases. Results go to data/placeholder_check.json. Safe to run again:
markets already checked are skipped.
"""
import json
import os
import sqlite3
import sys
import time

import httpx

from trustcheck.api import _get_json, fetch_price_history
from trustcheck.ingest import PLACEHOLDER_HIGH, PLACEHOLDER_LOW

OUT = "data/placeholder_check.json"
MARKET_URL = "https://gamma-api.polymarket.com/markets/"
DAY = 86400


def suspects():
    found = {}
    for path in ("data/trustcheck.db", "data/small_market_prices.db"):
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        found.update(conn.execute(
            "SELECT id, ref_ts FROM markets WHERE winner IS NOT NULL AND ref_price BETWEEN ? AND ?",
            (PLACEHOLDER_LOW, PLACEHOLDER_HIGH)))
        conn.close()
    return found


def check(market_id, ref_ts):
    raw = _get_json(MARKET_URL + market_id, {})
    yes_token = json.loads(raw["clobTokenIds"])[json.loads(raw["outcomes"]).index("Yes")]
    return {
        "question": raw.get("question"), "ref_ts": ref_ts,
        "created": raw.get("createdAt"), "started": raw.get("startDate"),
        # Same window as run_ingest: one day either side.
        "history": fetch_price_history(yes_token, ref_ts - DAY, ref_ts + DAY),
    }


def save(results):
    with open(OUT, "w") as f:
        json.dump(results, f)


def main():
    results = json.load(open(OUT)) if os.path.exists(OUT) else {}
    todo = {m: ts for m, ts in suspects().items() if m not in results}
    print(f"{len(todo)} markets to check")
    failed = 0
    for i, (market_id, ref_ts) in enumerate(todo.items(), start=1):
        try:
            results[market_id] = check(market_id, ref_ts)
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as err:
            failed += 1
            print(f"market {market_id} failed: {err!r}", flush=True)
            if failed >= 10 and failed == i:
                print("Every request is failing. Send Claude the last error.")
                sys.exit(1)
        if i % 25 == 0:
            save(results)
            print(f"{i}/{len(todo)}", flush=True)
        time.sleep(0.3)
    save(results)
    print(f"Done: {len(results)} checked, {failed} failed.")


if __name__ == "__main__":
    main()
