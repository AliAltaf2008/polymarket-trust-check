"""Which 50c prices count as a new market's default price, and which are real."""
import pytest

import run_ingest
from trustcheck.ingest import is_placeholder

REF = 1000


def points(*pairs):
    return [{"t": t, "p": p} for t, p in pairs]


@pytest.mark.parametrize("history, expected", [
    (points((800, 0.5), (900, 0.5), (1000, 0.5)), True),       # never moved
    (points((800, 0.495), (1000, 0.505)), True),               # tiny wobble
    (points((1010, 0.5), (1100, 0.8)), True),                  # opened just after: nothing earlier
    (points((800, 0.35), (900, 0.42), (1000, 0.5)), False),    # moved and landed on 50c
    (points((800, 0.5), (1000, 0.62)), False),                 # not 50c at the reference time
    (points((800, 0.49), (1000, 0.51)), True),                 # the edges count as 50c
    (points((800, 0.485), (1000, 0.5)), False),                # just outside the edge
    ([], False),                                               # no prices: no_ref_price handles it
])
def test_is_placeholder(history, expected):
    assert is_placeholder(history, REF) is expected


def test_a_price_after_the_reference_time_does_not_rescue_a_placeholder():
    assert is_placeholder(points((900, 0.5), (1000, 0.5), (1200, 0.9)), REF)


def test_ingest_drops_and_counts_placeholders(monkeypatch):
    record = {"id": "1", "yes_token_id": "t", "anchor_time": "2026-01-08T00:00:00Z",
              "is_sports": False, "winner": "No", "close_time": "2026-01-08T00:00:00Z"}
    ref = run_ingest.reference_time(record["anchor_time"])
    monkeypatch.setattr(run_ingest, "build_record", lambda raw: dict(record))
    monkeypatch.setattr(run_ingest.time, "sleep", lambda s: None)
    monkeypatch.setattr(run_ingest, "fetch_price_history", lambda *a: points((ref - 60, 0.5), (ref, 0.5)))
    kept, counts = run_ingest.ingest_page([{}], verbose=False)
    assert kept == [] and counts == {"placeholder": 1}

    monkeypatch.setattr(run_ingest, "fetch_price_history", lambda *a: points((ref - 60, 0.3), (ref, 0.5)))
    kept, counts = run_ingest.ingest_page([{}], verbose=False)
    assert len(kept) == 1 and kept[0]["ref_price"] == 0.5 and not counts
