"""Rebuilding the record: which 50c markets go, which stay, and which small markets are added."""
import json
import sqlite3

from small_market_test.add_overnight import add
from small_market_test.build_record import build, decide
from trustcheck.db import init_db, upsert_record

REF, HOUR = 1_000_000, 3600


def check(*pairs):
    return {"history": [{"t": REF + hours * HOUR, "p": p} for hours, p in pairs]}


def test_decide():
    assert decide(check((-12, 0.5), (0, 0.5)), REF) == ("remove", "placeholder")
    assert decide(check((8, 0.7)), REF) == ("remove", "no price within 6 hours")
    assert decide(check((-12, 0.3), (0, 0.5)), REF) == ("keep", 0.5)
    assert decide(check((2, 0.95)), REF) == ("keep", 0.95)
    assert decide(None, REF) == ("remove", "could not be checked")


def make_db(path, markets):
    conn = sqlite3.connect(path)
    init_db(conn)
    for market_id, volume, price in markets:
        upsert_record(conn, {"id": market_id, "question": market_id, "volume": volume, "ref_price": price,
                             "ref_ts": REF, "winner": "No", "tags": "[]"})
    conn.close()


def test_build(tmp_path):
    app, test, out, checks = (str(tmp_path / n) for n in ("app.db", "test.db", "new.db", "c.json"))
    make_db(app, [("normal", 90_000, 0.2), ("fake", 90_000, 0.5), ("real", 90_000, 0.5)])
    make_db(test, [("tiny", 2_000, 0.2), ("small", 8_000, 0.2), ("small_fake", 8_000, 0.5), ("big", 60_000, 0.2),
                   ("normal", 90_000, 0.9), ("fake", 90_000, 0.9)])
    with open(checks, "w") as f:
        json.dump({"fake": check((0, 0.5)), "real": check((-12, 0.3), (0, 0.5)), "small_fake": check((0, 0.5))}, f)

    log, added, skipped = build(out, app, test, checks)

    ids = {row[0] for row in sqlite3.connect(out).execute("SELECT id FROM markets")}
    assert ids == {"normal", "real", "small", "big"}
    # Markets the app already had are not brought back or overwritten by the test's copy.
    assert sqlite3.connect(out).execute("SELECT ref_price FROM markets WHERE id = 'normal'").fetchone()[0] == 0.2
    assert (len(log), added, skipped) == (2, 2, 1)
    # The app's own database is untouched.
    assert sqlite3.connect(app).execute("SELECT COUNT(*) FROM markets").fetchone()[0] == 3


def test_add_overnight_only_adds_new_markets(tmp_path):
    app, night, out = (str(tmp_path / n) for n in ("app.db", "night.db", "new.db"))
    make_db(app, [("old", 90_000, 0.2)])
    make_db(night, [("old", 90_000, 0.9), ("new", 8_000, 0.3)])
    assert add(out, app, night) == 1
    assert dict(sqlite3.connect(out).execute("SELECT id, ref_price FROM markets")) == {"old": 0.2, "new": 0.3}
    assert sqlite3.connect(app).execute("SELECT COUNT(*) FROM markets").fetchone()[0] == 1
