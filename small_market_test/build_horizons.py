"""Build a corrected copy of the app's record, with prices 7, 30 and 90 days before the scheduled end.

Run from the project folder:   python -m small_market_test.build_horizons [new file]

The app's own database is only read. A market has a price for a date only if it was still open then,
there is a price within 6 hours, and it isn't a placeholder 50c. Otherwise that price is left empty.
"""
import json
import sqlite3
import sys

from run_ingest import MAX_REFERENCE_GAP
from trustcheck.ingest import closed_before, is_placeholder, nearest_price, reference_time

APP_DB, PRICES_DB = "data/trustcheck.db", "data/horizon_prices.db"
COLUMNS = {7: "ref_price", 30: "ref_price_30", 90: "ref_price_90"}


def price_at(window, end_date, close_time, days):
    """The price `days` before the scheduled end, or None if it can't be used."""
    if closed_before(end_date, close_time, days):
        return None
    ref = reference_time(end_date, days)
    history = [{"t": t, "p": p} for t, p in window]
    if is_placeholder(history, ref):
        return None
    return nearest_price(history, ref, max_gap=MAX_REFERENCE_GAP)


def clean_time(text):
    """'2026-06-17 03:02:13.495+00:00:00' -> '2026-06-17T03:02:13+00:00' (every time is UTC)."""
    return text.replace(" ", "T", 1)[:19] + "+00:00"


def build(out="data/trustcheck.new.db", app_db=APP_DB, prices_db=PRICES_DB):
    app = sqlite3.connect(f"file:{app_db}?mode=ro", uri=True)
    downloaded = {row[0]: json.loads(row[1]) for row in
                  sqlite3.connect(f"file:{prices_db}?mode=ro", uri=True).execute("SELECT id, windows FROM prices")}
    new = sqlite3.connect(out)
    app.backup(new)                      # copies the whole database into the new file
    existing = {row[1] for row in new.execute("PRAGMA table_info(markets)")}
    for column in ("ref_price_30", "ref_price_90"):
        if column not in existing:
            new.execute(f"ALTER TABLE markets ADD COLUMN {column} REAL")

    counts = {"kept": 0, "new price": 0, "no usable price": 0, "closed early": 0}
    rows = new.execute("SELECT id, end_date, close_time, ref_price, ref_ts FROM markets "
                       "WHERE winner IS NOT NULL").fetchall()
    for market_id, end_date, close_time, old_price, old_ts in rows:
        close = clean_time(close_time)
        windows = downloaded.get(market_id, {"7": [], "30": [], "90": []})
        ref = reference_time(end_date, 7)
        if closed_before(end_date, close, 7):
            price, what = None, "closed early"
        elif old_price is not None and old_ts is not None and abs(old_ts - ref) <= 1:
            price, what = old_price, "kept"          # it was already taken on the right day
        else:
            price = price_at(windows["7"], end_date, close, 7)
            what = "no usable price" if price is None else "new price"
        counts[what] += 1
        new.execute(
            "UPDATE markets SET anchor_time=?, ref_ts=?, ref_price=?, ref_price_30=?, ref_price_90=? WHERE id=?",
            (end_date, ref, price, price_at(windows["30"], end_date, close, 30),
             price_at(windows["90"], end_date, close, 90), market_id))
    new.commit()
    new.close()
    return counts


if __name__ == "__main__":
    print(build(*sys.argv[1:2]))
