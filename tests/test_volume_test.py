"""Checks for the late-volume test, on made-up markets where the right answer is known."""
import sqlite3

import httpx
import numpy as np
import pandas as pd

from small_market_test import volume_analyze as va
from small_market_test import volume_collect as vc


def test_late_trading_stops_at_the_price_time(monkeypatch):
    pages = {None: ([(300, 10, 0.5), (200, 4, 0.25)], "next"), "next": ([(150, 2, 0.5), (100, 99, 0.9)], "more")}
    asked = []

    def fake_get(url, params):
        asked.append(params.get("cursor"))
        rows, cursor = pages[params.get("cursor")]
        return {"data": [{"timestamp": t, "size": s, "price": p} for t, s, p in rows],
                "pagination": {"next_cursor": cursor}}

    monkeypatch.setattr(vc, "_get_json", fake_get)
    assert vc.late_trading("0x1", 100) == (16, 7.0, 2, "complete")
    assert asked == [None, "next"]
    assert vc.late_trading("0x1", 100, max_pages=1)[3] == "page limit"


def test_late_trading_with_no_trades(monkeypatch):
    monkeypatch.setattr(vc, "_get_json", lambda url, params: {"data": None, "pagination": None})
    assert vc.late_trading("0x1", 0) == (0, 0, 1, "complete")


def test_verdicts():
    assert va.verdict(0.5, 4) == "REAL"
    assert va.verdict(-1, 1.5) == "EXPLAINED"
    assert va.verdict(-1, 3) == "INCONCLUSIVE"
    assert va.verdict(-3, -1) == "INCONCLUSIVE"


def simulated(true_gap, n=20_000, seed=0):
    """Fair prices plus true_gap. A surprise YES doubles or triples a market's late trading."""
    rng = np.random.default_rng(seed)
    price = rng.uniform(0.03, 0.9, n)
    yes = rng.random(n) < price + true_gap / 100
    then = np.exp(rng.normal(np.log(400_000), 0.8, n))
    late = then * rng.uniform(0.1, 0.5, n) * np.where(yes, 1 + 3 * (1 - price), 1)
    df = pd.DataFrame({"event_id": np.arange(n), "gap": 100 * (yes - price), "weight": 1.0,
                       "then": then, "volume": then + late})
    return df[df["volume"] >= 500_000]


def test_late_trading_alone_creates_a_gap_that_the_test_removes():
    df = simulated(0)
    assert va.weighted_gap(df, n=1000)[1] > 1                      # grouped by final volume: a fake gap
    assert va.verdict(*va.weighted_gap(df[df["then"] >= 500_000], n=1000)[1:]) == "EXPLAINED"


def test_a_real_gap_survives():
    df = simulated(4)
    assert va.verdict(*va.weighted_gap(df[df["then"] >= 500_000], n=1000)[1:]) == "REAL"


def test_collector_waits_out_a_dropout_and_fills_every_market(monkeypatch, tmp_path):
    calls, waits = [], []

    def flaky(condition_id, ref_ts):
        calls.append(condition_id)
        if 25 <= len(calls) <= 70:              # the connection drops partway through
            raise httpx.ConnectError("wifi")
        return 1.0, 0.5, 1, "complete"

    monkeypatch.setattr(vc, "OUT_DB", str(tmp_path / "late.db"))
    monkeypatch.setattr(vc, "jobs", lambda: [(str(i), f"c{i}", 0, "big") for i in range(100)])
    monkeypatch.setattr(vc, "late_trading", flaky)
    monkeypatch.setattr(vc.time, "sleep", waits.append)
    vc.main()
    vc.main()                                   # fills in the few that failed at the edges
    assert sqlite3.connect(vc.OUT_DB).execute("SELECT COUNT(*) FROM late").fetchone()[0] == 100
    assert waits
