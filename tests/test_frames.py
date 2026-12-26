"""Tests for trustcheck/frames.py: the pandas version of the similar-market record.

The most important ones are the parity tests: the pandas version must give exactly
the same answer as similar_record in stats.py, which is already tested and trusted.
"""
import importlib
import json
import random
import sqlite3
from pathlib import Path

import pytest

from trustcheck.db import init_db, upsert_record
from trustcheck.stats import BUCKET_EDGES, MIN_SAMPLE, NUM_BUCKETS, similar_record

REAL_DB = Path(__file__).resolve().parent.parent / "data" / "trustcheck.db"

# One price in the middle of each bucket, plus every edge (including 0 and 1).
MIDDLES = [(BUCKET_EDGES[i] + BUCKET_EDGES[i + 1]) / 2 for i in range(NUM_BUCKETS)]
PRICES = MIDDLES + BUCKET_EDGES


def frames():
    # Imported inside each test (not at the top), so that until frames.py exists
    # only these tests fail and the rest of the suite still runs.
    return importlib.import_module("trustcheck.frames")


def make_conn():
    conn = sqlite3.connect(":memory:")
    init_db(conn)
    return conn


def save(conn, market_id, ref_price=0.03, winner="No", tags=None, event_id="e1"):
    upsert_record(conn, {
        "id": market_id, "event_id": event_id, "ref_price": ref_price, "winner": winner,
        "tags": None if tags is None else json.dumps(tags),
    })


# ---------- load_markets_frame: which rows and columns come out ----------

# Protects the shape other code relies on. event_id is there for feature 3 (resampling events).
def test_frame_has_one_row_per_market_and_the_expected_columns():
    conn = make_conn()
    save(conn, "a", 0.03, "Yes", ["Politics"], event_id="e1")
    save(conn, "b", 0.60, "No", ["Weekly"], event_id="e2")

    df = frames().load_markets_frame(conn)

    assert set(df.columns) == {"id", "event_id", "ref_price", "yes", "recurring", "bucket"}
    rows = df.set_index("id")
    assert rows.loc["a", "event_id"] == "e1"
    assert rows.loc["a", "ref_price"] == 0.03
    assert rows.loc["a", "yes"] and not rows.loc["b", "yes"]
    assert rows.loc["b", "recurring"] and not rows.loc["a", "recurring"]
    assert rows.loc["a", "bucket"] == 1    # 1% to 5%
    assert rows.loc["b", "bucket"] == 7    # 60% to 70% (0.60 is on the edge, so it goes up)


# Protects the filter: unresolved markets and markets with no 7-day price can't be counted.
def test_frame_leaves_out_markets_without_a_winner_or_reference_price():
    conn = make_conn()
    save(conn, "kept")
    save(conn, "unresolved", winner=None)
    save(conn, "no_price", ref_price=None)

    assert list(frames().load_markets_frame(conn)["id"]) == ["kept"]


# Protects the True/False columns. If they were stored as plain objects, ~df["recurring"]
# (the "not recurring" filter) could give wrong results without any error.
def test_yes_and_recurring_are_real_boolean_columns():
    conn = make_conn()
    save(conn, "a")
    df = frames().load_markets_frame(conn)
    assert df["yes"].dtype == bool
    assert df["recurring"].dtype == bool


# Protects markets with missing or empty tags: they count as not recurring.
@pytest.mark.parametrize("tags", [None, [], ["Politics"]])
def test_markets_without_a_recurring_tag_are_not_recurring(tags):
    conn = make_conn()
    save(conn, "a", tags=tags)
    assert not frames().load_markets_frame(conn)["recurring"].iloc[0]


# Protects against hiding broken data: unreadable tags stop the load instead of being skipped.
def test_malformed_tags_raise():
    conn = make_conn()
    upsert_record(conn, {"id": "a", "ref_price": 0.03, "winner": "No", "tags": "not json"})
    with pytest.raises(ValueError):
        frames().load_markets_frame(conn)


# ---------- similar_record_frame: small cases worked out by hand ----------

def test_counts_yes_and_n_in_one_bucket():
    conn = make_conn()
    save(conn, "a", 0.02, "Yes")
    save(conn, "b", 0.03, "No")
    save(conn, "c", 0.04, "No")
    save(conn, "other_bucket", 0.60, "Yes")

    record = frames().similar_record_frame(frames().load_markets_frame(conn), 0.03)

    assert (record["n"], record["yes"]) == (3, 1)
    assert record["rate"] == pytest.approx(1 / 3)
    assert record["bucket"] == (0.01, 0.05)
    assert record["enough"] is False


def test_excluding_recurring_removes_them_from_n_and_yes():
    conn = make_conn()
    save(conn, "a", tags=["Politics"])
    save(conn, "b", winner="Yes", tags=["Weekly"])

    record = frames().similar_record_frame(
        frames().load_markets_frame(conn), 0.03, exclude_recurring=True)

    assert (record["n"], record["yes"]) == (1, 0)


# Protects the "not enough similar markets" cut-off, exactly at the minimum.
@pytest.mark.parametrize("count, expected", [(MIN_SAMPLE - 1, False), (MIN_SAMPLE, True)])
def test_enough_switches_at_the_minimum_sample(count, expected):
    conn = make_conn()
    for i in range(count):
        save(conn, f"m{i}")
    record = frames().similar_record_frame(frames().load_markets_frame(conn), 0.03)
    assert record["enough"] is expected


# Protects a brand-new database: no rows must mean "no rate", not a crash.
@pytest.mark.parametrize("exclude", [False, True])
def test_empty_database_gives_no_rate_and_no_crash(exclude):
    record = frames().similar_record_frame(
        frames().load_markets_frame(make_conn()), 0.03, exclude_recurring=exclude)
    assert (record["n"], record["yes"]) == (0, 0)
    assert record["rate"] is None and record["interval"] is None
    assert record["enough"] is False


@pytest.mark.parametrize("price", [-0.1, 1.5])
def test_out_of_range_price_raises(price):
    df = frames().load_markets_frame(make_conn())
    with pytest.raises(ValueError):
        frames().similar_record_frame(df, price)


# Protects feature 4: pandas returns its own number types (np.int64, np.bool_), which
# json.dumps rejects. The API needs ordinary Python numbers.
def test_record_can_be_turned_into_json():
    conn = make_conn()
    save(conn, "a", winner="Yes")
    record = frames().similar_record_frame(frames().load_markets_frame(conn), 0.03)
    json.dumps(record)


# Protects the shared table: one DataFrame serves every request, so reading it can't change it.
def test_making_a_record_does_not_change_the_frame():
    conn = make_conn()
    save(conn, "a", tags=["Weekly"])
    df = frames().load_markets_frame(conn)
    before = df.copy()
    frames().similar_record_frame(df, 0.03, exclude_recurring=True)
    assert df.equals(before)


# ---------- Parity: must match similar_record exactly ----------

def assert_parity(conn, days=7):
    df = frames().load_markets_frame(conn, days)
    for price in PRICES:
        for exclude in (False, True):
            old = similar_record(conn, price, exclude_recurring=exclude, days=days)
            new = frames().similar_record_frame(df, price, exclude_recurring=exclude)
            # Exact ==, not approx: both should do the same division on the same whole numbers.
            assert new == old, f"price={price}, exclude_recurring={exclude}"


# 600 made-up markets. The fixed seed means everyone gets the same "random" ones, so a
# failure can be repeated. Runs on GitHub too, where the real database isn't available.
def test_matches_similar_record_on_made_up_markets():
    rng = random.Random(135)
    conn = make_conn()
    for i in range(600):
        save(
            conn, f"m{i}",
            ref_price=rng.choice(BUCKET_EDGES + [rng.random(), rng.random() * 0.05, None]),
            winner=rng.choice(["Yes", "No", "No", None]),
            tags=rng.choice([None, [], ["Politics"], ["Weekly"], ["RECURRING", "Crypto"]]),
            event_id=f"e{rng.randrange(200)}",
        )
    assert_parity(conn)


# The real markets in the record. Skipped where the database file doesn't exist (it isn't in git).
@pytest.mark.skipif(not REAL_DB.exists(), reason="data/trustcheck.db is not on this machine")
def test_matches_similar_record_on_the_real_database():
    # mode=ro opens the file read-only, so a test can never change the real data.
    conn = sqlite3.connect(f"{REAL_DB.as_uri()}?mode=ro", uri=True)
    try:
        for days in (7, 30, 90):
            assert_parity(conn, days)
    finally:
        conn.close()
