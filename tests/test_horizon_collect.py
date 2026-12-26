"""The 7, 30 and 90 day download, against a made-up Polymarket."""
import json
import sqlite3

import httpx
import pytest

from small_market_test import horizon_collect as hc
from trustcheck.db import init_db, upsert_record
from trustcheck.ingest import reference_time

END = "2025-06-30T12:00:00Z"


def raw(i):
    return {"id": str(i), "outcomes": '["Yes", "No"]', "clobTokenIds": f'["yes{i}", "no{i}"]', "createdAt": "x"}


@pytest.fixture
def world(monkeypatch, tmp_path):
    app = str(tmp_path / "app.db")
    conn = sqlite3.connect(app)
    init_db(conn)
    for i in range(100):
        upsert_record(conn, {"id": str(i), "end_date": END, "winner": "No"})
    conn.close()
    calls = {"batch": 0, "single": 0, "history": 0, "tokens": set()}
    ref30 = reference_time(END, 30)

    def fake_get(url, params):
        if url == hc.GAMMA_KEYSET_URL:
            calls["batch"] += 1
            return {"markets": [raw(v) for k, v in params if k == "id"]}
        if url.startswith(hc.MARKET_URL):
            calls["single"] += 1
            return raw(url.rsplit("/", 1)[1])
        calls["history"] += 1
        calls["tokens"].add(params["token_id"])
        return {"data": [{"timestamp": ref30, "price": 0.3, "resolution_seconds": 43200},
                         {"timestamp": ref30 + 5 * hc.DAY, "price": 0.4, "resolution_seconds": 43200},
                         {"timestamp": ref30, "price": 1, "resolution_seconds": 0}], "pagination": {}}

    monkeypatch.setattr(hc, "APP_DB", app)
    monkeypatch.setattr(hc, "OUT_DB", str(tmp_path / "out.db"))
    monkeypatch.setattr(hc, "batch_works", True)
    monkeypatch.setattr(hc, "_get_json", fake_get)
    monkeypatch.setattr(hc.time, "sleep", lambda s: None)
    return {"calls": calls, "get": fake_get, "ref30": ref30}


def saved():
    return sqlite3.connect(hc.OUT_DB).execute("SELECT id, windows FROM prices").fetchall()


def test_keeps_only_points_near_each_date_and_uses_the_yes_token(world):
    hc.main()
    rows = saved()
    assert len(rows) == 100
    assert json.loads(rows[0][1]) == {"7": [], "30": [[world["ref30"], 0.3]], "90": []}
    assert world["calls"]["tokens"] == {f"yes{i}" for i in range(100)}
    assert (world["calls"]["batch"], world["calls"]["single"]) == (3, 0)


def test_falls_back_to_single_lookups_if_the_batch_filter_is_ignored(world, monkeypatch):
    def ignores_ids(url, params):
        if url == hc.GAMMA_KEYSET_URL:
            world["calls"]["batch"] += 1
            return {"markets": [raw(9999)]}
        return world["get"](url, params)

    monkeypatch.setattr(hc, "_get_json", ignores_ids)
    hc.main()
    assert len(saved()) == 100
    assert (world["calls"]["batch"], world["calls"]["single"]) == (1, 100)


def test_waits_out_a_dropout_and_resumes(world, monkeypatch):
    count = []

    def flaky(url, params):
        count.append(1)
        if 45 <= len(count) <= 52:
            raise httpx.ConnectError("wifi")
        return world["get"](url, params)

    monkeypatch.setattr(hc, "_get_json", flaky)
    hc.main()
    hc.main()
    assert len(saved()) == 100
