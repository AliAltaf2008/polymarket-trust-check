"""Checks for the small-market test, on made-up markets where the right answer is known."""
import sqlite3

import numpy as np
import pandas as pd
import pytest

from small_market_test import analyze, collect


def fake_markets(n, small_shift, seed=0):
    """Half small, half big. small_shift moves the small markets' true chance away from the price."""
    rng = np.random.default_rng(seed)
    volume = np.where(np.arange(n) % 2 == 0, 10_000, 100_000)
    price = rng.uniform(0.02, 0.98, n)
    chance = np.clip(price + np.where(volume < 42_600, small_shift, 0), 0, 1)
    return analyze.prepare(pd.DataFrame({
        "id": [str(i) for i in range(n)], "event_id": [str(i) for i in range(n)],
        "volume": volume, "ref_price": price, "tags": "[]", "end_date": "2025-06-01",
        "winner": np.where(rng.random(n) < chance, "Yes", "No"),
    }))


def verdict(df):
    return analyze.compare(df[df["volume"] < 42_600], df[df["volume"] >= 42_600], show=False)


def test_finds_a_real_difference():
    assert verdict(fake_markets(4000, small_shift=0.12)) == "DIFFERENT"


def test_identical_groups_are_rarely_called_different():
    results = [verdict(fake_markets(4000, 0, seed=s)) for s in range(20)]
    assert results.count("DIFFERENT") <= 3


def test_tiny_sample_is_inconclusive_not_same():
    assert verdict(fake_markets(200, 0, seed=1)) == "INCONCLUSIVE"


def test_cells_cover_every_band_without_gaps():
    cells = collect.make_cells()
    assert len(cells) == len(set(cells)) == 63
    spans = sorted({c[:2] for c in cells})
    assert spans[0][0] == 1_000 and spans[-1][1] == 5_000_000
    assert all(a[1] == b[0] for a, b in zip(spans, spans[1:]))


def test_collect_stops_at_target_and_caps_each_event(monkeypatch):
    raw = [{"id": str(i), "events": [{"id": str(i // 10)}]} for i in range(100)]
    monkeypatch.setattr(collect, "fetch_resolved_page", lambda **kw: (raw, None))
    monkeypatch.setattr(collect, "ingest_page", lambda markets, verbose: (markets, {}))
    monkeypatch.setattr(collect, "TARGET_PER_CELL", 20)
    saved = []
    monkeypatch.setattr(collect, "upsert_record", lambda conn, r: saved.append(r))
    kept, counts, stopped = collect.collect_cell(None, (1, 2, "a", "b"))
    assert (kept, stopped) == (20, "target reached")
    assert max(pd.Series([r["events"][0]["id"] for r in saved]).value_counts()) == 3


def test_full_run_and_resume(monkeypatch, tmp_path):
    db = str(tmp_path / "t.db")
    calls = []

    def fake_page(volume_min, volume_max, end_date_min, **kw):
        calls.append(1)
        return [{"id": f"{volume_min}-{end_date_min}-{i}", "v": volume_min + 1, "d": end_date_min,
                 "yes": i % 2} for i in range(30)], None

    def fake_ingest(markets, verbose):
        m = markets[0]
        return [{"id": m["id"], "event_id": m["id"], "volume": m["v"], "end_date": m["d"],
                 "ref_price": 0.5, "winner": "Yes" if m["yes"] else "No", "tags": "[]"}], {"no_ref_price": 1}

    monkeypatch.setattr(collect, "TEST_DB", db)
    monkeypatch.setattr(collect, "fetch_resolved_page", fake_page)
    monkeypatch.setattr(collect, "ingest_page", fake_ingest)
    collect.main()
    collect.main()                       # the second run has nothing left to do
    assert len(calls) == 63
    assert sqlite3.connect(db).execute("SELECT COUNT(*) FROM markets").fetchone()[0] == 63 * 30
    assert analyze.main(db) in {"SAME", "INCONCLUSIVE", "DIFFERENT"}


def test_stops_when_every_price_request_fails(monkeypatch):
    raw = [{"id": str(i)} for i in range(100)]
    monkeypatch.setattr(collect, "fetch_resolved_page", lambda **kw: (raw, None))
    monkeypatch.setattr(collect, "ingest_page", lambda markets, verbose: ([], {"history_error": 1}))
    with pytest.raises(collect.PriceHistoryDown):
        collect.collect_cell(None, (1, 2, "a", "b"))
