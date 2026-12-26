"""Building the 7/30/90 day record: which prices are kept, replaced or left empty."""
import json
import sqlite3

from small_market_test.build_horizons import build
from trustcheck.db import init_db, upsert_record
from trustcheck.ingest import reference_time

END = "2025-06-30T12:00:00Z"
DAY = 86400


def test_build(tmp_path):
    app, prices, out = (str(tmp_path / n) for n in ("app.db", "prices.db", "new.db"))
    ref = {d: reference_time(END, d) for d in (7, 30, 90)}
    conn = sqlite3.connect(app)
    init_db(conn)
    for market_id, close, old_ts in [
        ("right_day", "2025-07-01T00:00:00Z", ref[7]),              # already correct: price untouched
        ("closed_june_26", "2025-06-26T00:00:00Z", ref[7] - DAY * 4),   # early, but open a week before
        ("closed_june_10", "2025-06-10T00:00:00Z", 1),              # gone at 7 days, open at 30
        ("no_date", "2025-07-01T00:00:00Z", None),                  # an old row with no saved date
    ]:
        upsert_record(conn, {"id": market_id, "end_date": END, "close_time": close, "winner": "Yes",
                             "ref_price": 0.9, "ref_ts": old_ts})
    conn.close()

    windows = json.dumps({"7": [[ref[7], 0.2]], "30": [[ref[30], 0.3]],
                          "90": [[ref[90] - 100, 0.5], [ref[90], 0.5]]})     # 90 days: a placeholder
    conn = sqlite3.connect(prices)
    conn.execute("CREATE TABLE prices (id, windows)")
    conn.executemany("INSERT INTO prices VALUES (?, ?)",
                     [(m, windows) for m in ("right_day", "closed_june_26", "closed_june_10", "no_date")])
    conn.commit()
    conn.close()

    counts = build(out, app, prices)
    rows = {r[0]: r[1:] for r in sqlite3.connect(out).execute(
        "SELECT id, ref_price, ref_price_30, ref_price_90 FROM markets")}
    assert rows == {"right_day": (0.9, 0.3, None), "closed_june_26": (0.2, 0.3, None),
                    "closed_june_10": (None, 0.3, None), "no_date": (0.2, 0.3, None)}
    assert counts == {"kept": 1, "new price": 2, "no usable price": 0, "closed early": 1}
