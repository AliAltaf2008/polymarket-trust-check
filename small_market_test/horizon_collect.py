"""Download each market's price 7, 30 and 90 days before its SCHEDULED end.

Run from the project folder:   caffeinate -is python -m small_market_test.horizon_collect

One request brings a market's whole price history (a point every 12 hours), and only the points
around the three dates are kept, in data/horizon_prices.db. The app's database is only read.
Safe to stop (Ctrl+C) and run again.
"""
import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from small_market_test.volume_collect import RETRY_WAITS
from trustcheck.api import GAMMA_KEYSET_URL, PRICES_URL, _get_json
from trustcheck.ingest import reference_time

APP_DB, OUT_DB = "data/trustcheck.db", "data/horizon_prices.db"
MARKET_URL = "https://gamma-api.polymarket.com/markets/"
HORIZONS = [7, 30, 90]
DAY = 86400
WORKERS = 4
GROUP = 40
batch_works = True       # turned off if Polymarket ignores a request for several markets at once


def yes_token(raw):
    return json.loads(raw["clobTokenIds"])[json.loads(raw["outcomes"]).index("Yes")]


def look_up(ids):
    """{id: raw market}. Asks for many at once, and singly for any that don't come back."""
    global batch_works
    found = {}
    if batch_works:
        params = [("closed", "true"), ("limit", 100)] + [("id", i) for i in ids]
        try:
            rows = _get_json(GAMMA_KEYSET_URL, params).get("markets") or []
        except httpx.HTTPStatusError:
            rows = []
        # Only trust markets we asked for: an ignored filter would return other ones.
        found = {str(r["id"]): r for r in rows if str(r["id"]) in ids}
        batch_works = len(found) >= len(ids) / 2
    return found


def full_history(token):
    points, cursor = [], None
    while True:
        params = {"token_id": token, "interval": "max"}
        if cursor:
            params["cursor"] = cursor
        body = _get_json(PRICES_URL, params)
        points += [[p["timestamp"], float(p["price"])]
                   for p in body.get("data") or [] if p["resolution_seconds"] != 0]
        cursor = (body.get("pagination") or {}).get("next_cursor")
        if not cursor:
            return points


def windows(points, end_date):
    """{days: the points within a day of that date}"""
    out = {}
    for days in HORIZONS:
        ref = reference_time(end_date, days)
        out[days] = [p for p in points if abs(p[0] - ref) <= DAY]
    return out


def read_market(job):
    market_id, end_date, raw = job
    try:
        raw = raw or _get_json(MARKET_URL + market_id, {})
        points = full_history(yes_token(raw))
        return (market_id, end_date, raw.get("createdAt"), len(points),
                json.dumps(windows(points, end_date)))
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as err:
        return market_id, err


def read_group(pool, group):
    """If every market in a group fails, the connection is down, so wait and try again."""
    for wait in [*RETRY_WAITS, None]:
        try:
            raws = look_up([m for m, _ in group])
            results = list(pool.map(read_market, [(m, end, raws.get(m)) for m, end in group]))
        except httpx.HTTPError as err:
            results = [(m, err) for m, _ in group]
        if wait is None or any(len(r) > 2 for r in results):
            return results
        print(f"No connection ({results[-1][1]!r}). Trying again in {wait}s", flush=True)
        time.sleep(wait)


def main():
    app = sqlite3.connect(f"file:{APP_DB}?mode=ro", uri=True)
    markets = app.execute("SELECT id, end_date FROM markets WHERE winner IS NOT NULL ORDER BY id").fetchall()
    app.close()
    out = sqlite3.connect(OUT_DB)
    out.execute("CREATE TABLE IF NOT EXISTS prices (id TEXT PRIMARY KEY, end_date, created, points, windows)")
    done = {row[0] for row in out.execute("SELECT id FROM prices")}
    todo = [m for m in markets if m[0] not in done]
    print(f"{len(todo)} markets to read ({len(done)} already done). Ctrl+C stops it safely.", flush=True)
    started, count, failed = time.time(), 0, 0
    with ThreadPoolExecutor(WORKERS) as pool:
        for start in range(0, len(todo), GROUP):
            results = read_group(pool, todo[start:start + GROUP])
            good = [r for r in results if len(r) > 2]
            out.executemany("INSERT OR REPLACE INTO prices VALUES (?,?,?,?,?)", good)
            out.commit()
            count += len(good)
            failed += len(results) - len(good)
            if not good:
                print(f"\nStill failing: {results[-1][1]!r}. Run the same command to carry on.")
                break
            if (start // GROUP) % 5 == 4:
                minutes = (time.time() - started) / 60
                left = minutes / count * (len(todo) - start - GROUP)
                print(f"{count} read, {failed} failed, {minutes:.0f} min, about {left:.0f} min left", flush=True)
        else:
            print(f"\nDone: {count} read, {failed} failed."
                  + (" Run the same command once more to retry those." if failed else ""))
    out.close()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped. Everything so far is saved; run the same command to carry on.")
