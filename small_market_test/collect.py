"""Collect resolved markets of every size for the small-market test.

Run from the project folder:   python -m small_market_test.collect

Saves to its own file (data/small_market_prices.db), so the app's database is never touched.
The Dec 24 run was made before ingest_page dropped placeholder 50c prices. A new run drops them.
Safe to stop (Ctrl+C) and run again: finished slices are skipped.
"""
import sqlite3
import sys
import time
from collections import Counter

import httpx

from run_ingest import ingest_page
from trustcheck.api import fetch_resolved_page
from trustcheck.db import init_db, upsert_record

TEST_DB = "data/small_market_prices.db"

# Small markets are the bands below 42,600, the smallest volume in the app's record.
BAND_EDGES = [1_000, 5_000, 10_000, 20_000, 42_600, 100_000, 500_000, 5_000_000]
SLICES_PER_BAND = 3
WINDOWS = [
    ("2024-01-01T00:00:00Z", "2025-01-01T00:00:00Z"),
    ("2025-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
    ("2026-01-01T00:00:00Z", "2026-12-01T00:00:00Z"),
]
TARGET_PER_CELL = 60
MAX_PAGES = 40
PAGE_SIZE = 100
# One election can have 50 near-identical markets. A cap stops it from filling a whole slice.
MAX_PER_EVENT = 3
MAX_FAILURES_IN_A_ROW = 10


class PriceHistoryDown(Exception):
    """Every price request is failing, so carrying on would only save empty slices."""


def make_cells():
    """Every (volume_min, volume_max, date_min, date_max) to collect.

    The API returns the highest volume first, so one wide band would only give its top end.
    Each band is cut into slices that grow by the same ratio, and each slice is collected
    separately, one slice per band at a time, so a stopped run is still balanced. The top slices
    go first because they overlap the app's record, which lets us check the new prices early.
    """
    cells = []
    for s in reversed(range(SLICES_PER_BAND)):
        for lo, hi in zip(BAND_EDGES, BAND_EDGES[1:]):
            ratio = (hi / lo) ** (1 / SLICES_PER_BAND)
            for date_min, date_max in WINDOWS:
                cells.append((round(lo * ratio**s), round(lo * ratio**(s + 1)), date_min, date_max))
    return cells


def event_id(raw):
    events = raw.get("events") or []
    return events[0]["id"] if events else raw.get("id")


def collect_cell(conn, cell):
    """Collect one slice. Returns (kept, counts of dropped markets, why it stopped)."""
    volume_min, volume_max, date_min, date_max = cell
    kept_total, counts, per_event, cursor = 0, Counter(), Counter(), None
    failures_in_a_row = 0

    for _ in range(MAX_PAGES):
        raw_markets, cursor = fetch_resolved_page(
            cursor=cursor, limit=PAGE_SIZE, volume_min=volume_min, volume_max=volume_max,
            end_date_min=date_min, end_date_max=date_max,
        )
        for raw in raw_markets:
            event = event_id(raw)
            if per_event[event] >= MAX_PER_EVENT:
                counts["event_cap"] += 1
                continue
            # The app's own ingest code decides what is kept, so both records follow the same rules.
            kept, dropped = ingest_page([raw], verbose=False)
            counts.update(dropped)
            if dropped.get("history_error"):
                failures_in_a_row += 1
                if failures_in_a_row >= MAX_FAILURES_IN_A_ROW:
                    raise PriceHistoryDown
            elif kept or dropped.get("no_ref_price") or dropped.get("placeholder"):
                failures_in_a_row = 0
            for record in kept:
                upsert_record(conn, record)
                per_event[event] += 1
                kept_total += 1
            if kept_total >= TARGET_PER_CELL:
                return kept_total, counts, "target reached"
        if not raw_markets or not cursor:
            return kept_total, counts, "no more markets"
        time.sleep(0.3)
    return kept_total, counts, "page limit"


def main():
    conn = sqlite3.connect(TEST_DB)
    init_db(conn)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS cells (volume_min, volume_max, date_min, date_max, kept, "
        "no_ref_price, history_error, sports, no_winner, other, stopped, finished_at, "
        "PRIMARY KEY (volume_min, volume_max, date_min))"
    )
    cells = make_cells()
    done = {tuple(r) for r in conn.execute("SELECT volume_min, volume_max, date_min FROM cells")}
    started, failures, ran = time.time(), 0, 0

    for i, cell in enumerate(cells, start=1):
        if cell[:3] in done:
            continue
        try:
            kept, counts, stopped = collect_cell(conn, cell)
        except PriceHistoryDown:
            print(f"\nStopped: {MAX_FAILURES_IN_A_ROW} price requests failed in a row. "
                  "Send Claude the last error above.")
            sys.exit(1)
        except httpx.HTTPError as err:
            # Not marked as finished, so the next run tries this slice again.
            failures += 1
            print(f"[{i}/{len(cells)}] failed: {err!r}", flush=True)
            if failures >= 3:
                print("Three slices failed. Check the connection, then run this again.")
                sys.exit(1)
            continue
        ran += 1
        main_reasons = ("no_ref_price", "history_error", "sports", "no_winner")
        other = sum(n for reason, n in counts.items() if reason not in main_reasons)
        conn.execute(
            "INSERT INTO cells VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (*cell, kept, *(counts[r] for r in main_reasons), other, stopped, time.time()),
        )
        conn.commit()
        total = conn.execute("SELECT COUNT(*) FROM markets").fetchone()[0]
        minutes = (time.time() - started) / 60
        print(f"[{i}/{len(cells)}] ${cell[0]:,}-{cell[1]:,} {cell[2][:4]}: kept {kept} ({stopped}). "
              f"Total {total}, {minutes:.0f} min", flush=True)

    conn.close()
    if failures:
        print("\nSome slices failed. Run this again to fill them in.")
    else:
        print("\nAll slices collected. Next: python -m small_market_test.analyze")


if __name__ == "__main__":
    main()
