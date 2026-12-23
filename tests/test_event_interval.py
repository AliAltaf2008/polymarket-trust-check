"""Tests for event_interval in trustcheck/frames.py: a 95% range made by resampling whole events."""
import pandas as pd
import pytest

from trustcheck.frames import event_interval
from trustcheck.stats import bucket_index, wilson_interval


def make_frame(events, price=0.40, recurring=False):
    """One inner list per event, one True/False (resolved YES?) per market in that event."""
    rows = [
        {"event_id": f"{price}-{recurring}-{i}", "ref_price": price, "yes": yes,
         "recurring": recurring, "bucket": bucket_index(price)}
        for i, markets in enumerate(events)
        for yes in markets
    ]
    return pd.DataFrame(rows, columns=["event_id", "ref_price", "yes", "recurring", "bucket"])


def width(interval):
    return interval[1] - interval[0]


def test_an_empty_bucket_gives_none():
    assert event_interval(make_frame([[True], [False]], price=0.40), 0.03) is None


def test_the_range_contains_the_observed_rate():
    low, high = event_interval(make_frame([[True]] * 30 + [[False]] * 70), 0.40)
    assert 0 <= low < 0.30 < high <= 1


def test_the_same_seed_gives_the_same_range():
    df = make_frame([[True]] * 30 + [[False]] * 70)
    assert event_interval(df, 0.40, seed=7) == event_interval(df, 0.40, seed=7)


def test_only_markets_in_the_same_bucket_count():
    df = make_frame([[True]] * 30 + [[False]] * 70, price=0.40)
    other = make_frame([[True]] * 500, price=0.90)
    assert event_interval(pd.concat([df, other], ignore_index=True), 0.40) == event_interval(df, 0.40)


def test_recurring_markets_can_be_left_out():
    df = make_frame([[True]] * 30 + [[False]] * 70)
    recurring = make_frame([[True]] * 500, recurring=True)
    both = pd.concat([df, recurring], ignore_index=True)
    assert event_interval(both, 0.40, exclude_recurring=True) == event_interval(df, 0.40)
    assert event_interval(both, 0.40) != event_interval(df, 0.40)


def test_a_single_event_is_drawn_whole():
    # Only one event to draw, so every resample is identical: 3 YES of 4.
    # If single markets were drawn instead, the rates would vary and this would be a real range.
    assert event_interval(make_frame([[True, True, True, False]]), 0.40) == pytest.approx((0.75, 0.75))


def test_every_market_counts_equally_not_every_event():
    # 50 events with 9 YES markets each, 50 events with 1 NO market each: 450 of 500 = 90%.
    # Averaging the 100 event rates would give 50%, which is wrong.
    low, high = event_interval(make_frame([[True] * 9] * 50 + [[False]] * 50), 0.40)
    assert low < 0.90 < high
    assert low > 0.70


def test_one_market_per_event_is_close_to_wilson():
    # With no related markets there is nothing to correct, so the two ranges should nearly agree.
    result = event_interval(make_frame([[True]] * 120 + [[False]] * 180), 0.40)
    assert result == pytest.approx(wilson_interval(120, 300), abs=0.02)


def test_related_markets_give_a_wider_range():
    # Both have 50 YES of 100. In the first, each event's 10 markets all end the same way.
    related = event_interval(make_frame([[True] * 10] * 5 + [[False] * 10] * 5), 0.40)
    separate = event_interval(make_frame([[True]] * 50 + [[False]] * 50), 0.40)
    assert width(related) > 2 * width(separate)


@pytest.mark.parametrize("yes, expected", [(False, (0.0, 0.0)), (True, (1.0, 1.0))])
def test_all_the_same_result_gives_no_width(yes, expected):
    # Known weakness of resampling: it looks certain here. This is why the Wilson range is kept.
    assert event_interval(make_frame([[yes]] * 50), 0.40) == expected


def test_the_result_is_plain_python_floats():
    # NumPy numbers would cause trouble later when the API turns the report into JSON.
    result = event_interval(make_frame([[True]] * 30 + [[False]] * 70), 0.40)
    assert [type(x) for x in result] == [float, float]
