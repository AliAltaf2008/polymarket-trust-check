"""Long unattended download of more resolved markets, to narrow the app's 95% ranges.

Run from the project folder:   caffeinate -is python -m small_market_test.overnight

Saves to its own file (data/overnight.db); the app's database is only read. It works through the
slices from collect.py in turns, about 50 markets per turn, so it is balanced whenever it stops.
Safe to stop (Ctrl+C) and run again: it remembers how far down each slice it got.
"""
import sqlite3
import time
from collections import Counter
from datetime import datetime

import httpx

from run_ingest import ingest_page
from small_market_test.collect import (
    MAX_FAILURES_IN_A_ROW, MAX_PER_EVENT, PAGE_SIZE, TEST_DB, PriceHistoryDown, event_id, make_cells,
)
from trustcheck.api import fetch_resolved_page
from trustcheck.db import init_db, upsert_record

OUT_DB = "data/overnight.db"
# Everything ever saved, including the removed 50c markets in backup6, so nothing comes back.
KNOWN_DBS = ["data/trustcheck.db", "data/trustcheck.backup6.db", TEST_DB]
WINDOW_2023 = ("2023-01-01T00:00:00Z", "2024-01-01T00:00:00Z")
VOLUME_MIN = 5_000
TARGET = None       # stop after this many new markets, or None to keep going
KEEP_PER_TURN = 50
PAGES_PER_TURN = 10
RETRY_WAITS = [30, 60, 120, 300, 600, 600, 900, 900, 1800, 1800]    # about 2 hours in total


def overnight_cells():
    """The collect.py slices from $5,000 up, plus the same slices for 2023."""
    cells = [c for c in make_cells() if c[0] >= VOLUME_MIN]
    spans = list(dict.fromkeys(c[:2] for c in cells))
    return cells + [(*span, *WINDOW_2023) for span in spans]


def known_markets(paths):
    """{id: (event_id, volume, end_date)} for every market already saved."""
    known = {}
    for path in paths:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        for market_id, *rest in conn.execute("SELECT id, event_id, volume, end_date FROM markets"):
            known[market_id] = tuple(rest)
        conn.close()
    return known


def start_state(cells, test_db=TEST_DB):
    """Where each slice starts: [highest volume still to check, finished?].

    Results come highest volume first, so the first download has already checked everything
    above the smallest market it kept in a slice.
    """
    conn = sqlite3.connect(f"file:{test_db}?mode=ro", uri=True)
    state = {}
    for lo, hi, date_min, date_max in cells:
        row = conn.execute("SELECT stopped FROM cells WHERE volume_min=? AND volume_max=? AND date_min=?",
                           (lo, hi, date_min)).fetchone()
        top, finished = hi, False
        if row:
            finished = row[0] == "no more markets"
            lowest = conn.execute(
                "SELECT MIN(volume) FROM markets WHERE volume BETWEEN ? AND ? AND end_date >= ? AND end_date < ?",
                (lo, hi, date_min, date_max)).fetchone()[0]
            top = lowest if lowest is not None else hi
        state[(lo, hi, date_min, date_max)] = [top, finished]
    conn.close()
    return state


def take_turn(conn, cell, top, known, per_event):
    """Check the next markets down in one slice. Returns (kept, counts, new top, finished?)."""
    lo, _, date_min, date_max = cell
    kept_total, counts, cursor, failures = 0, Counter(), None, 0
    lowest = top
    for _ in range(PAGES_PER_TURN):
        raw_markets, cursor = fetch_resolved_page(
            cursor=cursor, limit=PAGE_SIZE, volume_min=lo, volume_max=top,
            end_date_min=date_min, end_date_max=date_max)
        for raw in raw_markets:
            lowest = min(lowest, float(raw.get("volumeNum") or lowest))
            market_id, event = raw.get("id"), event_id(raw)
            if market_id in known:
                counts["already have"] += 1
                continue
            if per_event[event] >= MAX_PER_EVENT:
                counts["event_cap"] += 1
                continue
            try:
                kept, dropped = ingest_page([raw], verbose=False)
            except (KeyError, ValueError, TypeError) as err:      # one odd market must not end the night
                print(f"skipped market {market_id}: {err!r}", flush=True)
                counts["odd_data"] += 1
                continue
            counts.update(dropped)
            if dropped.get("history_error"):
                failures += 1
                if failures >= MAX_FAILURES_IN_A_ROW:
                    raise PriceHistoryDown
            elif kept or dropped.get("no_ref_price") or dropped.get("placeholder"):
                failures = 0
            for record in kept:
                upsert_record(conn, record)
                known[market_id] = (event, record["volume"], record.get("end_date"))
                per_event[event] += 1
                kept_total += 1
            if kept_total >= KEEP_PER_TURN:
                return kept_total, counts, lowest, False
        if not raw_markets or not cursor:
            return kept_total, counts, lowest, True
        time.sleep(0.3)
    return kept_total, counts, lowest, False


def main():
    conn = sqlite3.connect(OUT_DB)
    init_db(conn)
    conn.execute("CREATE TABLE IF NOT EXISTS progress (volume_min, volume_max, date_min, top, finished, "
                 "kept, no_ref_price, PRIMARY KEY (volume_min, volume_max, date_min))")
    cells = overnight_cells()
    state = start_state(cells)
    totals = {cell: [0, 0] for cell in cells}
    by_key = {cell[:3]: cell for cell in cells}
    for lo, hi, date_min, top, finished, kept, missing in conn.execute("SELECT * FROM progress"):
        cell = by_key[(lo, hi, date_min)]
        state[cell], totals[cell] = [top, bool(finished)], [kept, missing]

    known = known_markets(KNOWN_DBS + [OUT_DB])
    # At most 3 markets per event in each slice, counting the ones already saved.
    per_event = {cell: Counter(
        event for event, volume, end in known.values()
        if end and cell[0] <= volume <= cell[1] and cell[2] <= end < cell[3]) for cell in cells}

    def saved():
        return conn.execute("SELECT COUNT(*) FROM markets").fetchone()[0]

    failures = 0
    print(f"{len(cells)} slices, {len(known)} markets already saved. "
          "Runs until every slice is finished. Ctrl+C stops it safely.", flush=True)
    reason = "every slice is finished"
    while any(not finished for _, finished in state.values()):
        for cell in cells:
            top, finished = state[cell]
            if finished:
                continue
            if TARGET is not None and saved() >= TARGET:
                reason = "target reached"
                break
            try:
                kept, counts, new_top, finished = take_turn(conn, cell, top, known, per_event[cell])
            except (httpx.HTTPError, PriceHistoryDown, ValueError, KeyError) as err:
                if failures >= len(RETRY_WAITS):
                    reason = "too many failures in a row. Run the same command to carry on"
                    break
                wait = RETRY_WAITS[failures]
                failures += 1
                print(f"Connection problem ({err!r}). Trying again in {wait}s", flush=True)
                time.sleep(wait)
                continue                       # this slice is tried again on the next round
            failures = 0
            # Nothing further down means the slice can't move on, so call it finished.
            finished = finished or new_top >= top
            state[cell] = [new_top, finished]
            totals[cell][0] += kept
            totals[cell][1] += counts["no_ref_price"]
            conn.execute("INSERT OR REPLACE INTO progress VALUES (?,?,?,?,?,?,?)",
                         (*cell[:3], new_top, int(finished), *totals[cell]))
            conn.commit()
            left = sum(not f for _, f in state.values())
            print(f"{datetime.now():%H:%M} ${cell[0]:,}-{cell[1]:,} {cell[2][:4]}: +{kept}"
                  f"{' (slice finished)' if finished else ''}. New markets: {saved()}. Slices left: {left}",
                  flush=True)
        if reason != "every slice is finished":
            break
    print(f"\nStopped: {reason}. {saved()} new markets saved in {OUT_DB}.")
    conn.close()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped. Everything so far is saved; run the same command to carry on.")
