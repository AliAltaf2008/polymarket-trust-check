"""Add the overnight download to a copy of the app's record. The app's own database is only read.

Run from the project folder:   python -m small_market_test.add_overnight [new file]

The overnight markets already went through ingest_page, so they follow the same rules as the rest
(no sports, a price within 6 hours, no placeholder 50c). A market the app already has is left alone.
"""
import sqlite3
import sys

from trustcheck.db import COLUMNS, RECORD_UPSERT_SQL

APP_DB, OVERNIGHT_DB = "data/trustcheck.db", "data/overnight.db"


def add(out="data/trustcheck.new.db", app_db=APP_DB, overnight_db=OVERNIGHT_DB):
    app = sqlite3.connect(f"file:{app_db}?mode=ro", uri=True)
    extra = sqlite3.connect(f"file:{overnight_db}?mode=ro", uri=True)
    new = sqlite3.connect(out)
    app.backup(new)                      # copies the whole database into the new file

    already = {row[0] for row in new.execute("SELECT id FROM markets")}
    records = [dict(zip(COLUMNS, row)) for row in extra.execute(f"SELECT {', '.join(COLUMNS)} FROM markets")]
    records = [r for r in records if r["id"] not in already]
    new.executemany(RECORD_UPSERT_SQL, records)
    new.commit()
    new.close()
    return len(records)


if __name__ == "__main__":
    print(f"Added {add(*sys.argv[1:2])} markets")
