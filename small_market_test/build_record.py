"""Build a cleaned, extended copy of the app's record. The app's own database is only read.

Run from the project folder:   python -m small_market_test.build_record [new file] [starting record]
The Dec 24 record was built from the record before it: data/trustcheck.backup6.db.

1. Every market the app has at 49-51c goes through today's ingest rules again, using the history
   check_placeholders.py saved: no price within 6 hours -> removed, placeholder -> removed,
   otherwise it keeps the price those rules give.
2. Adds the markets over $5,000 from the small-market test, minus placeholders. A market the app
   already had is left as step 1 decided.
"""
import json
import sqlite3
import sys

from run_ingest import MAX_REFERENCE_GAP
from trustcheck.db import COLUMNS, RECORD_UPSERT_SQL
from trustcheck.ingest import PLACEHOLDER_HIGH, PLACEHOLDER_LOW, is_placeholder, nearest_price

APP_DB, TEST_DB = "data/trustcheck.db", "data/small_market_prices.db"
CHECKS = "data/placeholder_check.json"
VOLUME_MIN = 5_000


def decide(check, ref_ts):
    """("remove", why) or ("keep", price) for one market saved at 49-51c."""
    if check is None:
        return "remove", "could not be checked"
    price = nearest_price(check["history"], ref_ts, max_gap=MAX_REFERENCE_GAP)
    if price is None:
        return "remove", "no price within 6 hours"
    if is_placeholder(check["history"], ref_ts):
        return "remove", "placeholder"
    return "keep", price


def build(out="data/trustcheck.new.db", app_db=APP_DB, test_db=TEST_DB, checks_path=CHECKS):
    with open(checks_path) as f:
        checks = json.load(f)
    app = sqlite3.connect(f"file:{app_db}?mode=ro", uri=True)
    test = sqlite3.connect(f"file:{test_db}?mode=ro", uri=True)
    new = sqlite3.connect(out)
    app.backup(new)                      # copies the whole database into the new file

    already = {row[0] for row in app.execute("SELECT id FROM markets")}
    log = []
    suspects = new.execute(
        "SELECT id, question, ref_price, ref_ts, winner FROM markets "
        "WHERE winner IS NOT NULL AND ref_price BETWEEN ? AND ?",
        (PLACEHOLDER_LOW, PLACEHOLDER_HIGH)).fetchall()
    for market_id, question, old_price, ref_ts, winner in suspects:
        action, detail = decide(checks.get(market_id), ref_ts)
        if action == "remove":
            new.execute("DELETE FROM markets WHERE id = ?", (market_id,))
        else:
            new.execute("UPDATE markets SET ref_price = ? WHERE id = ?", (detail, market_id))
        log.append((action, detail, old_price, winner, question, market_id))

    added = skipped = 0
    rows = test.execute(
        f"SELECT {', '.join(COLUMNS)} FROM markets WHERE volume >= ?",
        (VOLUME_MIN,)).fetchall()
    for row in rows:
        record = dict(zip(COLUMNS, row))
        if record["id"] in already:
            continue
        if PLACEHOLDER_LOW <= record["ref_price"] <= PLACEHOLDER_HIGH:
            action, _ = decide(checks.get(record["id"]), record["ref_ts"])
            if action == "remove":
                skipped += 1
                continue
        new.execute(RECORD_UPSERT_SQL, record)
        added += 1
    new.commit()
    new.close()
    return log, added, skipped


if __name__ == "__main__":
    log, added, skipped = build(*sys.argv[1:3])
    for action, detail, old_price, winner, question, _ in sorted(log, key=str):
        print(f"{action:<7} {str(detail):<24} was {old_price}  {winner:<3} {question}")
    print(f"\nAdded {added} markets, left out {skipped} placeholders")
