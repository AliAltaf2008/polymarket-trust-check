import sqlite3

import pytest

from trustcheck.db import init_db, upsert_record
from trustcheck.report import (
    TRADE_SIZES,
    build_report,
    cost_line,
    cost_per_share,
    pick_record_days,
    sample_volume_floor,
    similar_line,
)

LIVE = {"exponent": 1, "rate": 0.05, "takerOnly": True, "rebateRate": 0.25}
BOOK = {"bids": [(0.48, 1000.0)], "asks": [(0.50, 100.0), (0.52, 200.0)],
        "tick_size": 0.01, "min_order_size": 5.0}                       # mid 0.49
MARKET = {"question": "Will it happen?", "slug": "will-it-happen", "feesEnabled": False}


def make_conn():
    conn = sqlite3.connect(":memory:")    
    init_db(conn)
    return conn


def save_markets(conn, price, yes, no):
    for i in range(yes):
        upsert_record(conn, {"id": f"y{price}-{i}", "ref_price": price, "winner": "Yes"})
    for i in range(no):
        upsert_record(conn, {"id": f"n{price}-{i}", "ref_price": price, "winner": "No"})


def test_the_report_has_one_cost_per_trade_size_in_order():
    report = build_report(MARKET, BOOK, make_conn())
    assert [c["dollars"] for c in report["costs"]] == list(TRADE_SIZES)


def test_midpoint_and_spread_are_reported():
    report = build_report(MARKET, BOOK, make_conn())
    assert report["mid"] == pytest.approx(0.49)
    assert report["spread"] == pytest.approx(0.02)


def test_question_and_slug_come_through():
    report = build_report(MARKET, BOOK, make_conn())
    assert report["question"] == "Will it happen?"
    assert report["slug"] == "will-it-happen"


def test_similar_markets_are_looked_up_at_the_midpoint():
    conn = make_conn()
    save_markets(conn, 0.40, yes=7, no=28)        
    report = build_report(MARKET, BOOK, conn)      
    assert report["similar_all"]["n"] == 35
    assert report["similar_all"]["yes"] == 7


def test_the_no_recurring_lookup_is_separate_from_the_all_lookup():
    conn = make_conn()
    save_markets(conn, 0.40, yes=2, no=3)
    report = build_report(MARKET, BOOK, conn)
    assert report["similar_no_recurring"]["n"] == 5   


def test_a_market_with_fees_charges_them():
    market = {**MARKET, "feesEnabled": True, "feeSchedule": LIVE}
    report = build_report(market, BOOK, make_conn())
    assert report["fee_schedule"] == LIVE
    assert all(c["fee"] > 0 for c in report["costs"])


def test_a_market_without_fees_has_a_zero_fee():
    report = build_report(MARKET, BOOK, make_conn())
    assert report["fee_schedule"] is None
    assert all(c["fee"] == 0.0 for c in report["costs"])


def test_a_one_sided_book_has_no_similar_record_and_says_why():
    one_sided = {**BOOK, "bids": []}
    report = build_report(MARKET, one_sided, make_conn())
    assert report["mid"] is None
    assert report["similar_all"] is None
    assert report["similar_no_recurring"] is None
    assert "no_bids" in report["flags"]


def test_a_healthy_book_has_no_flags():
    assert build_report(MARKET, BOOK, make_conn())["flags"] == []


def test_a_market_without_a_question_does_not_crash():
    report = build_report({"feesEnabled": False}, BOOK, make_conn())
    assert report["question"] is None

def cost(**overrides):
    base = {"dollars": 100, "shares": 200.0, "spent": 100.0, "unfilled": 0.0,
            "avg_price": 0.5, "cost_dollars": 2.0, "fee": 1.0,
            "total_cost": 3.0, "total_pct": 0.03}
    return {**base, **overrides}

def test_cost_line_normal():
    line = cost_line(cost())
    assert "trade cost $2.00" in line and "fee $1.00" in line and "$3.00 (3.0%)" in line

def test_cost_line_no_bids():
    line = cost_line(cost(cost_dollars=None, total_cost=None, total_pct=None, avg_price=0.002))
    assert "0.2¢/share" in line and "no bids" in line

def test_cost_line_no_asks():
    assert "no asks" in cost_line(cost(shares=0, avg_price=None))

def test_cost_line_partial_fill():
    assert "only $60.00 fillable" in cost_line(cost(spent=60.0, unfilled=40.0))

def rec(**overrides):
    base = {"bucket": (0.05, 0.3), "n": 326, "yes": 60, "rate": 0.184,
            "interval": (0.146, 0.230), "enough": True}
    return {**base, **overrides}

def test_similar_line_normal():
    line = similar_line("all", rec())
    assert "5%-30%" in line and "60 of 326" in line and "18.4%" in line
    assert "14.6% to 23.0%" in line

def test_similar_line_none():
    assert similar_line("all", None) == "all: not available"

def test_similar_line_not_enough():
    line = similar_line("all", rec(n=12, enough=False, interval=None))
    assert "not enough similar markets" in line and "12" in line
    assert "%" in line
    assert "resolved YES" not in line  

def test_cost_per_share_divides_total_cost_by_shares_kept():
    # $3.00 total over 150 shares kept is 2 cents per share.
    assert cost_per_share(cost(shares_net=150.0)) == pytest.approx(0.02)


def test_cost_per_share_is_none_without_bids():
    # No bids: no midpoint, so total_cost is None and there is nothing to spread out.
    assert cost_per_share(cost(total_cost=None, shares_net=150.0)) is None


def test_cost_per_share_is_none_when_nothing_was_bought():
    # Dividing by zero shares would crash, so it must return None first.
    assert cost_per_share(cost(shares=0, shares_net=0)) is None


def save_with_volume(conn, market_id, volume, winner="Yes", ref_price=0.40):
    upsert_record(conn, {"id": market_id, "volume": volume, "winner": winner, "ref_price": ref_price})


def test_sample_floor_is_the_smallest_volume_among_kept_markets():
    conn = make_conn()
    save_with_volume(conn, "a", 90000.0)
    save_with_volume(conn, "b", 42600.0)
    save_with_volume(conn, "c", 500000.0)
    assert sample_volume_floor(conn) == pytest.approx(42600.0)


def test_sample_floor_ignores_rows_the_record_does_not_use():
    # Same filter as similar_record: a row without a winner or a ref_price isn't in the record,
    # so its volume must not lower the floor.
    conn = make_conn()
    save_with_volume(conn, "kept", 50000.0)
    save_with_volume(conn, "no-winner", 100.0, winner=None)
    save_with_volume(conn, "no-price", 200.0, ref_price=None)
    assert sample_volume_floor(conn) == pytest.approx(50000.0)


def test_sample_floor_is_none_for_an_empty_database():
    assert sample_volume_floor(make_conn()) is None


def test_report_includes_volume_and_sample_floor():
    conn = make_conn()
    save_with_volume(conn, "kept", 42600.0)
    report = build_report({**MARKET, "volumeNum": "1234.5"}, BOOK, conn)
    assert report["volume"] == pytest.approx(1234.5)     # text from the API becomes a number
    assert report["sample_floor"] == pytest.approx(42600.0)


@pytest.mark.parametrize("raw", [None, "n/a"])
def test_report_volume_is_none_when_missing_or_unreadable(raw):
    market = dict(MARKET) if raw is None else {**MARKET, "volumeNum": raw}
    assert build_report(market, BOOK, make_conn())["volume"] is None


# validate_amount is looked up on the module inside each test (not imported at the top),
# so that until it exists only these tests fail and the rest of the file still runs.
from trustcheck import report as report_module


# Protects the happy path: whole and fractional dollar amounts up to the $1,000,000 cap
# are accepted and always come back as floats.
@pytest.mark.parametrize("x", [1, 100, 250.5, 1_000_000])
def test_validate_amount_accepts_valid_amounts_and_returns_floats(x):
    result = report_module.validate_amount(x)
    assert isinstance(result, float)
    assert result == x


# Protects against bad input slipping through: text, None, booleans (which are ints in
# Python), NaN, infinity, zero, negatives and anything over the $1,000,000 cap.
@pytest.mark.parametrize("x", ["100", None, True, False, float("nan"), float("inf"),
                               0, -5, 1_000_001])
def test_validate_amount_rejects_invalid_amounts(x):
    with pytest.raises(ValueError):
        report_module.validate_amount(x)


# Protects that a single custom amount replaces the fixed sizes instead of being added to them.
def test_build_report_with_one_custom_amount_has_exactly_one_cost():
    report = build_report(MARKET, BOOK, make_conn(), amounts=(250,))
    assert len(report["costs"]) == 1
    assert report["costs"][0]["dollars"] == 250


# Protects that custom amounts keep the order they were given in (not sorted).
def test_build_report_keeps_custom_amounts_in_the_order_given():
    report = build_report(MARKET, BOOK, make_conn(), amounts=(100, 5000))
    assert [c["dollars"] for c in report["costs"]] == [100, 5000]


# Protects that build_report validates every amount, so a bad one can't reach trade_cost.
def test_build_report_rejects_an_invalid_amount():
    with pytest.raises(ValueError):
        build_report(MARKET, BOOK, make_conn(), amounts=(100, -5))


# Protects v1 behaviour: leaving out amounts still gives the three fixed sizes.
def test_build_report_without_amounts_uses_the_fixed_sizes():
    report = build_report(MARKET, BOOK, make_conn())
    assert [c["dollars"] for c in report["costs"]] == [100, 500, 1000]


# Protects the display of amounts: whole dollars have no decimals, anything else shows cents.
@pytest.mark.parametrize("amount, expected", [
    (100.0, "$100"),
    (5000.0, "$5,000"),
    (250.5, "$250.50"),
])
def test_format_dollars(amount, expected):
    assert report_module.format_dollars(amount) == expected


# Protects the sentence view: validated amounts are floats, and must not show as "$100.0".
def test_cost_line_shows_whole_dollar_amounts_without_decimals():
    assert cost_line(cost(dollars=100.0)).startswith("$100:")


# ---------- NO side, break-even, end date, rating ----------
from datetime import datetime, timezone

from trustcheck.report import break_even, days_until_end, market_rating

NOW = datetime(2026, 12, 22, tzinfo=timezone.utc)


def book_at(bid, ask, bid_size=100_000.0, ask_size=100_000.0):
    return {"bids": [(bid, bid_size)], "asks": [(ask, ask_size)],
            "tick_size": 0.01, "min_order_size": 5.0}


def test_no_at_97_cents_uses_the_1_to_5_percent_yes_bucket():
    conn = make_conn()
    save_markets(conn, 0.03, yes=2, no=48)
    save_markets(conn, 0.90, yes=40, no=0)      # the wrong bucket, if 0.97 were looked up directly
    s = build_report(MARKET, book_at(0.96, 0.98), conn, side="no")["similar_all"]
    assert (s["hits"], s["n"]) == (48, 50)
    assert s["bucket"] == pytest.approx((0.95, 0.99))


def test_no_at_90_cents_uses_the_10_to_20_percent_bucket_despite_float_rounding():
    conn = make_conn()
    save_markets(conn, 0.15, yes=5, no=35)
    s = build_report(MARKET, book_at(0.89, 0.91), conn, side="no")["similar_all"]
    assert (s["hits"], s["n"]) == (35, 40)


def test_yes_is_the_default_side_and_is_not_flipped():
    conn = make_conn()
    save_markets(conn, 0.40, yes=7, no=28)
    report = build_report(MARKET, BOOK, conn)
    assert report["side"] == "yes"
    assert "hits" not in report["similar_all"]


def test_build_report_rejects_an_unknown_side():
    with pytest.raises(ValueError):
        build_report(MARKET, BOOK, make_conn(), side="maybe")


def test_no_side_without_bids_has_no_record():
    report = build_report(MARKET, {**BOOK, "bids": []}, make_conn(), side="no")
    assert report["similar_all"] is None


def test_similar_line_says_no_for_a_flipped_record():
    conn = make_conn()
    save_markets(conn, 0.03, yes=2, no=48)
    s = build_report(MARKET, book_at(0.96, 0.98), conn, side="no")["similar_all"]
    line = similar_line("All", s)
    assert "95%-99%" in line
    assert "48 of 50 resolved NO" in line


def test_break_even_matches_the_live_site_check():
    # Phil Murphy: $100 bought 47,505 shares after the fee.
    assert break_even({"spent": 100, "shares_net": 47505}) == pytest.approx(0.002105, abs=1e-6)


def test_break_even_is_none_when_nothing_was_bought():
    assert break_even({"spent": 0, "shares_net": 0}) is None


@pytest.mark.parametrize("raw, expected", [
    ("2026-12-29T00:00:00Z", 7),
    ("2026-12-21", -1),
    (None, None),
    ("NOW()", None),
])
def test_days_until_end(raw, expected):
    assert days_until_end({"endDate": raw}, NOW) == expected


@pytest.mark.parametrize("end, far", [
    ("2027-06-20T00:00:00Z", False),      # exactly 180 days
    ("2027-06-21T00:00:00Z", True),
    ("2028-11-07T00:00:00Z", True),
    (None, False),
])
def test_far_from_end(end, far):
    report = build_report({**MARKET, "endDate": end}, BOOK, make_conn(), now=NOW)
    assert report["far_from_end"] is far


@pytest.mark.parametrize("days_left, expected", [
    (None, 7), (-3, 7), (0, 7), (14, 7), (14.1, 30), (52, 30), (52.1, 90), (700, 90),
])
def test_pick_record_days(days_left, expected):
    assert pick_record_days(days_left) == expected


# Protects against comparing a far-off market with prices taken a week before the end.
@pytest.mark.parametrize("end, days, yes", [
    ("2026-12-28T00:00:00Z", 7, 1),
    ("2027-01-21T00:00:00Z", 30, 2),
    ("2027-03-22T00:00:00Z", 90, 3),
])
def test_report_uses_the_record_that_fits_the_time_left(end, days, yes):
    conn = make_conn()
    for i in range(3):
        upsert_record(conn, {"id": str(i), "winner": "Yes", "volume": 100.0 * (i + 1)})
    conn.execute("UPDATE markets SET ref_price = 0.4 WHERE id IN ('2')")
    conn.execute("UPDATE markets SET ref_price_30 = 0.4 WHERE id IN ('1', '2')")
    conn.execute("UPDATE markets SET ref_price_90 = 0.4")
    report = build_report({**MARKET, "endDate": end}, BOOK, conn, now=NOW)
    assert report["record_days"] == days
    assert report["similar_all"]["n"] == report["similar_no_recurring"]["n"] == yes
    assert report["sample_floor"] == {7: 300.0, 30: 200.0, 90: 100.0}[days]


def test_rules_come_through():
    report = build_report({**MARKET, "description": "Resolves YES if..."}, BOOK, make_conn())
    assert report["rules"] == "Resolves YES if..."


@pytest.mark.parametrize("bid, ask, label", [
    (0.49, 0.50, "Smooth"),     # 1% cost
    (0.45, 0.50, "Mixed"),      # 5% cost
    (0.30, 0.50, "Rough"),      # 20% cost
])
def test_rating_follows_the_cost(bid, ask, label):
    assert market_rating(book_at(bid, ask))["label"] == label


def test_a_thin_best_bid_lowers_the_rating_one_step():
    assert market_rating(book_at(0.49, 0.50, bid_size=10))["label"] == "Mixed"


def test_rating_is_rough_when_100_dollars_cannot_be_filled():
    assert market_rating(book_at(0.49, 0.50, ask_size=10))["label"] == "Rough"


@pytest.mark.parametrize("empty", ["bids", "asks"])
def test_rating_is_rough_with_an_empty_side(empty):
    rating = market_rating({**book_at(0.49, 0.50), empty: []})
    assert rating["label"] == "Rough"
    assert rating["cost_pct"] is None


def test_rating_does_not_depend_on_the_amount_entered():
    small = build_report(MARKET, BOOK, make_conn(), amounts=[5])
    large = build_report(MARKET, BOOK, make_conn(), amounts=[50_000])
    assert small["rating"] == large["rating"]
