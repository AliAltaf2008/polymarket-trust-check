"""The overnight download, against a made-up Polymarket with known markets."""
import sqlite3

import httpx
import pytest

from small_market_test import overnight
from trustcheck.db import init_db, upsert_record

CELL = (5_000, 6_000, "2025-01-01T00:00:00Z", "2026-01-01T00:00:00Z")


def market(i, volume, event=None):
    return {"id": str(i), "volumeNum": volume, "events": [{"id": event or f"e{i}"}]}


def record(raw):
    return {"id": raw["id"], "event_id": raw["events"][0]["id"], "volume": raw["volumeNum"],
            "end_date": "2025-06-01T00:00:00Z", "ref_price": 0.3, "winner": "No", "tags": "[]"}


@pytest.fixture
def world(monkeypatch, tmp_path):
    """300 markets from $5,999 down. The first download already checked the top 100."""
    markets = [market(i, 5_999 - i) for i in range(300)]
    test_db, out_db = str(tmp_path / "test.db"), str(tmp_path / "out.db")
    conn = sqlite3.connect(test_db)
    init_db(conn)
    conn.execute("CREATE TABLE cells (volume_min, volume_max, date_min, stopped)")
    conn.execute("INSERT INTO cells VALUES (?,?,?,?)", (*CELL[:3], "target reached"))
    for raw in (markets[50], markets[99]):
        upsert_record(conn, record(raw))
    conn.commit()
    conn.close()
    asked = []

    def fake_page(cursor, limit, volume_min, volume_max, end_date_min, end_date_max):
        rows = [m for m in markets if volume_min <= m["volumeNum"] <= volume_max]
        start = cursor or 0
        more = start + limit if start + limit < len(rows) else None
        return rows[start:start + limit], more

    def fake_ingest(raws, verbose):
        asked.append(raws[0]["id"])
        return [record(raws[0])], {}

    monkeypatch.setattr(overnight, "TEST_DB", test_db)
    monkeypatch.setattr(overnight, "OUT_DB", out_db)
    monkeypatch.setattr(overnight, "KNOWN_DBS", [test_db])
    monkeypatch.setattr(overnight, "overnight_cells", lambda: [CELL])
    monkeypatch.setattr(overnight.start_state, "__defaults__", (test_db,))
    monkeypatch.setattr(overnight, "fetch_resolved_page", fake_page)
    monkeypatch.setattr(overnight, "ingest_page", fake_ingest)
    monkeypatch.setattr(overnight.time, "sleep", lambda s: None)
    return {"out": out_db, "asked": asked, "markets": markets, "page": fake_page}


def saved_ids(path):
    return {int(r[0]) for r in sqlite3.connect(path).execute("SELECT id FROM markets")}


def test_continues_below_the_first_download_and_takes_each_market_once(world):
    overnight.main()
    assert saved_ids(world["out"]) == set(range(100, 300))
    assert len(world["asked"]) == len(set(world["asked"])) == 200


def test_running_again_after_a_stop_carries_on(world, monkeypatch):
    monkeypatch.setattr(overnight, "TARGET", 60)
    overnight.main()
    first = saved_ids(world["out"])
    assert 60 <= len(first) < 200
    monkeypatch.setattr(overnight, "TARGET", 10_000)
    overnight.main()
    assert saved_ids(world["out"]) == set(range(100, 300))
    assert len(world["asked"]) == 200


def test_survives_a_connection_drop(world, monkeypatch):
    calls = []

    def flaky(**kw):
        calls.append(1)
        if len(calls) in (2, 3):
            raise httpx.ConnectError("wifi")
        return world["page"](**kw)

    monkeypatch.setattr(overnight, "fetch_resolved_page", flaky)
    overnight.main()
    assert saved_ids(world["out"]) == set(range(100, 300))


def test_one_odd_market_is_skipped(world, monkeypatch):
    normal = overnight.ingest_page

    def odd(raws, verbose):
        if raws[0]["id"] == "150":
            raise TypeError("price was null")
        return normal(raws, verbose)

    monkeypatch.setattr(overnight, "ingest_page", odd)
    overnight.main()
    assert saved_ids(world["out"]) == set(range(100, 300)) - {150}


def test_event_cap_counts_markets_already_saved(world):
    for raw in world["markets"][100:110]:
        raw["events"] = [{"id": "e50"}]          # market 50 is already saved for this event
    overnight.main()
    assert len(saved_ids(world["out"]) & set(range(100, 110))) == 2


def test_event_cap_holds_when_one_events_markets_are_asked_together(world):
    for raw in world["markets"][100:110]:
        raw["events"] = [{"id": "big"}]
    overnight.main()
    # The first three, as if they had been asked one at a time.
    assert saved_ids(world["out"]) & set(range(100, 110)) == {100, 101, 102}


def test_a_market_created_too_late_is_never_asked_for(world):
    world["markets"][150].update({
        "conditionId": "c", "outcomes": '["Yes", "No"]', "outcomePrices": '["0", "1"]',
        "clobTokenIds": '["1", "2"]', "closed": True, "umaEndDate": "2025-06-02T00:00:00Z",
        "endDate": "2025-06-02T00:00:00Z", "createdAt": "2025-06-01T00:00:00Z"})
    overnight.main()
    assert "150" not in world["asked"]
    assert saved_ids(world["out"]) == set(range(100, 300)) - {150}


def test_stops_when_every_price_group_has_enough(world, monkeypatch, capsys):
    monkeypatch.setattr(overnight, "NUM_BUCKETS", 6)             # the made-up markets are all at 30c
    monkeypatch.setattr(overnight, "ENOUGH_PER_GROUP", 0)
    overnight.main()
    assert saved_ids(world["out"]) == set()
    assert "every price group has enough markets" in capsys.readouterr().out


def test_still_short_counts_each_market_once(world):
    overnight.main()
    conn = sqlite3.connect(world["out"])
    # 200 new markets and 2 already saved, all at 30c.
    group = overnight.bucket_index(0.3)
    assert overnight.still_short(overnight.KNOWN_DBS[0], conn)[group] == overnight.ENOUGH_PER_GROUP - 202


def test_a_dead_price_service_stops_the_turn(world, monkeypatch):
    monkeypatch.setattr(overnight, "ingest_page", lambda raws, verbose: ([], {"history_error": 1}))
    conn = sqlite3.connect(world["out"])
    with overnight.ThreadPoolExecutor(4) as pool, pytest.raises(overnight.PriceHistoryDown):
        overnight.take_turn(conn, CELL, 6_000, {}, overnight.Counter(), pool)
