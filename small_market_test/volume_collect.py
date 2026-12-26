"""How much of each big market's volume came AFTER the price we saved?

Run from the project folder:   caffeinate -is python -m small_market_test.volume_collect

Reads each market's trades, newest first, until it reaches the time of the saved price. Saves the
totals to data/late_volume.db. The app's database is only read. Safe to stop and run again.
"""
import random
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from trustcheck.api import _get_json

TRADES_URL = "https://data-api.polymarket.com/v2/trades"
APP_DB, OUT_DB = "data/trustcheck.db", "data/late_volume.db"
SOURCES = ["data/small_market_prices.db", "data/overnight.db"]
VOLUME_MIN, VOLUME_MAX = 500_000, 5_000_000
MAX_PAGES = 150
WORKERS = 4
RETRY_WAITS = [15, 30, 60, 120, 300, 600, 600, 900, 900, 1800]    # about 1.5 hours in total
CALIBRATION = 60        # small markets read in full, to learn how Polymarket counts volume


def late_trading(condition_id, ref_ts, max_pages=MAX_PAGES):
    """Shares and dollars traded after ref_ts. ref_ts 0 means every trade."""
    shares = dollars = 0.0
    cursor = None
    for page in range(1, max_pages + 1):
        params = {"condition": condition_id, "limit": 1000}
        if cursor:
            params["cursor"] = cursor
        body = _get_json(TRADES_URL, params)
        rows = body.get("data") or []
        for trade in rows:
            if trade["timestamp"] <= ref_ts:
                return shares, dollars, page, "complete"
            shares += float(trade["size"])
            dollars += float(trade["size"]) * float(trade["price"])
        cursor = (body.get("pagination") or {}).get("next_cursor")
        if not rows or not cursor:
            return shares, dollars, page, "complete"
    return shares, dollars, max_pages, "page limit"


def jobs():
    """[(id, condition_id, ref_ts, kind)]: calibration markets first, then big ones in random order."""
    app = sqlite3.connect(f"file:{APP_DB}?mode=ro", uri=True)
    # Only the systematic downloads: the November markets were not chosen evenly by volume.
    new_ids = set()
    for path in SOURCES:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        new_ids.update(row[0] for row in conn.execute("SELECT id FROM markets"))
        conn.close()
    # Trades go back three years, so 2023 is left out.
    query = ("SELECT id, condition_id, ref_ts FROM markets WHERE winner IS NOT NULL AND ref_price IS NOT NULL "
             "AND end_date >= '2024-02-01' AND volume >= ? AND volume < ? ORDER BY id")
    rng = random.Random(0)
    big = [row for row in app.execute(query, (VOLUME_MIN, VOLUME_MAX)) if row[0] in new_ids]
    small = [row for row in app.execute(query, (5_000, 20_000)) if row[0] in new_ids]
    app.close()
    rng.shuffle(big)
    return ([(m, c, 0, "calibration") for m, c, _ in rng.sample(small, min(CALIBRATION, len(small)))]
            + [(m, c, ts, "big") for m, c, ts in big])


def run_job(job):
    market_id, condition_id, ref_ts, kind = job
    try:
        return (market_id, kind, *late_trading(condition_id, ref_ts))
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as err:
        return market_id, err


def read_group(pool, group):
    """Read a group of markets. If every one fails the connection is down, so wait and try again."""
    for wait in [*RETRY_WAITS, None]:
        results = list(pool.map(run_job, group))
        if wait is None or any(len(r) > 2 for r in results):
            return results
        print(f"No connection. Trying again in {wait}s", flush=True)
        time.sleep(wait)


def main():
    out = sqlite3.connect(OUT_DB)
    out.execute("CREATE TABLE IF NOT EXISTS late (id TEXT PRIMARY KEY, kind, shares, dollars, pages, status)")
    done = {row[0] for row in out.execute("SELECT id FROM late")}
    todo = [job for job in jobs() if job[0] not in done]
    print(f"{len(todo)} markets to read ({len(done)} already done). Ctrl+C stops it safely.", flush=True)
    started, count, failed = time.time(), 0, 0
    with ThreadPoolExecutor(WORKERS) as pool:
        # In small groups, so Ctrl+C stops quickly and progress is saved often.
        for start in range(0, len(todo), 20):
            results = read_group(pool, todo[start:start + 20])
            good = [r for r in results if len(r) > 2]
            out.executemany("INSERT OR REPLACE INTO late VALUES (?,?,?,?,?,?)", good)
            out.commit()
            count += len(good)
            failed += len(results) - len(good)
            if not good:
                print(f"\nStill failing: {results[-1][1]!r}. Run the same command to carry on.")
                break
            if (start // 20) % 5 == 4:
                minutes = (time.time() - started) / 60
                left = minutes / max(count, 1) * (len(todo) - start - 20)
                print(f"{count} read, {minutes:.0f} min, about {left:.0f} min left", flush=True)
        else:
            if failed:
                print(f"\n{failed} markets failed. Run the same command once more to fill them in.")
            else:
                print("\nDone. Next: python -m small_market_test.volume_analyze")
    out.close()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped. Everything so far is saved; run the same command to carry on.")
