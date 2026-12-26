from trustcheck.orderbook import book_flags, fee_schedule_for, trade_cost
from trustcheck.stats import PRICE_COLUMNS, flip_record, similar_record
from datetime import datetime, timezone
import math

TRADE_SIZES = (100, 500, 1000)
MAX_AMOUNT= 1_000_000

# The record has prices from 7, 30 and 90 days before the scheduled end. The one used is the closest
# match to the time left. The cutoffs sit between them as ratios: sqrt(7 x 30) and sqrt(30 x 90).
USE_7_DAYS_UP_TO = 14
USE_30_DAYS_UP_TO = 52
# Much further out than 90 days, even the 90-day record is a weak match.
FAR_FROM_END_DAYS = 180

# Market rating. The cutoffs are our own choice, not Polymarket's.
RATING_AMOUNT = 100          # always the same amount, so the rating describes the market, not the user's trade
SMOOTH_MAX_COST = 0.03
MIXED_MAX_COST = 0.10
RATING_LEVELS = ("Smooth", "Mixed", "Rough")

def sample_volume_floor(conn, days=7):
    """Smallest volume among the markets the similar-market record uses, or None if there are none."""
    # Same filter as similar_record, so the floor describes exactly the markets being compared.
    # Read from the database rather than hard-coded, so it stays right after another ingest.
    # MIN() skips NULLs and gives NULL (None in Python) when no rows match.
    row = conn.execute(
        f"SELECT MIN(volume) FROM markets WHERE winner IS NOT NULL AND {PRICE_COLUMNS[days]} IS NOT NULL"
    ).fetchone()
    return row[0]

def _market_volume(market):
    """The market's volumeNum as a float, or None if it is missing or unreadable."""
    raw = market.get("volumeNum")
    if raw is None:
        return None
    # The API sometimes sends numbers as text, so convert; anything unreadable becomes None.
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None

def validate_amount(amount):
    """Return amount as a float or an error if the amount isnt a usable dollar amount"""
    if isinstance(amount, bool):
        raise ValueError("Amount should be a number, not true or false")

    if not isinstance(amount, (int, float)):
        raise ValueError(f"amount must be a number, received {amount!r}")

    if not math.isfinite(amount):
        raise ValueError('amount must be a finite number')

    if amount <= 0 or amount > MAX_AMOUNT:
        raise ValueError(f"amount must be above $0 and at most ${MAX_AMOUNT:,}")

    return float(amount)

def days_until_end(market, now=None):
    """Days until the market's scheduled end, or None if the date is missing or unreadable."""
    raw = market.get("endDate")
    try:
        end = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        # AttributeError: no date (None). ValueError: text that isn't a date, like "NOW()".
        return None
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    return (end - now).total_seconds() / 86400

def pick_record_days(days_left):
    """Which record fits a market with this many days left: 7, 30 or 90."""
    if days_left is None or days_left <= USE_7_DAYS_UP_TO:
        return 7
    return 30 if days_left <= USE_30_DAYS_UP_TO else 90

def break_even(c):
    """How likely the outcome must be for this buy to cover its costs, as a fraction (0.25 = 25%).
    A winning share pays $1, so this is the dollars spent per share you keep."""
    if c["shares_net"] <= 0:
        return None
    return c["spent"] / c["shares_net"]

def market_rating(book, fee_schedule=None):
    """How easy and cheap this side is to trade right now. It says nothing about who will win."""
    c = trade_cost(book, RATING_AMOUNT, fee_schedule)

    if c["shares"] == 0:
        return {"label": "Rough", "cost_pct": None, "reasons": ["nobody is selling"]}
    if c["total_pct"] is None:
        return {"label": "Rough", "cost_pct": None, "reasons": ["nobody is offering to buy so the cost can't be measured"]}

    pct = c["total_pct"]
    reasons = [f"buying ${RATING_AMOUNT} costs about {pct:.1%}"]

    if pct <= SMOOTH_MAX_COST:
        level = 0
    elif pct <= MIXED_MAX_COST:
        level = 1
    else:
        level = 2

    # A wide spread already shows up in the cost, so only the thin bid lowers the rating separately.
    if "thin_best_bid" in book_flags(book):
        level = min(level + 1, 2)
        reasons.append("the best offer to buy is small")
    if c["unfilled"] > 0:
        level = 2
        reasons.append(f"there isn't ${RATING_AMOUNT} for sale")

    return {"label": RATING_LEVELS[level], "cost_pct": pct, "reasons": reasons}

def build_report(market, book, conn, amounts= TRADE_SIZES, side="yes", now=None):
    """`book` must be the order book of the side being bought."""
    if side not in ("yes", "no"):
        raise ValueError(f"side must be 'yes' or 'no', got {side!r}")
    amounts = [validate_amount(a) for a in amounts]
    schedule = fee_schedule_for(market)


    costs = [dict(trade_cost(book, d, schedule), dollars = d) for d in amounts]

    mid = costs[0]["mid"]
    spread = costs[0]["spread"]
    days_left = days_until_end(market, now)
    record_days = pick_record_days(days_left)

    if mid is not None:
        # The record is stored by YES price, so NO at 97 cents is looked up as YES at 3 cents.
        # round() matters: 1 - 0.9 is 0.09999999999999998, which would land in the bucket below.
        yes_price = mid if side == "yes" else round(1 - mid, 6)
        similar_all = similar_record(conn, yes_price, days=record_days)
        similar_no_recurring = similar_record(conn, yes_price, exclude_recurring=True, days=record_days)
        if side == "no":
            similar_all = flip_record(similar_all)
            similar_no_recurring = flip_record(similar_no_recurring)
    else:
        similar_all = None
        similar_no_recurring = None

    return {
        "side": side,
        "rating": market_rating(book, schedule),
        "end_date": market.get("endDate") if days_left is not None else None,
        "days_left": days_left,
        "far_from_end": days_left is not None and days_left > FAR_FROM_END_DAYS,
        "rules": market.get("description"),
        "question": market.get("question"),
        "slug": market.get("slug"),
        "mid": mid,
        "spread": spread,
        "tick_size": book["tick_size"],
        "fee_schedule": schedule,
        "costs": costs,
        "similar_all": similar_all,
        "similar_no_recurring": similar_no_recurring,
        "record_days": record_days,
        "flags": book_flags(book),
        "volume": _market_volume(market),
        "sample_floor": sample_volume_floor(conn, record_days),
    }

def format_dollars(amount):
    """Format dollar amounts as text"""
    if amount == int(amount):
        return f"${amount:,.0f}"

    return f"${amount:,.2f}"

def cost_line(c):
    d = format_dollars(c["dollars"])

    if c["shares"] == 0:
        return f"{d}: nothing to buy (no asks)"

    note = f" (only ${c['spent']:.2f} fillable)" if c["unfilled"] > 0 else ""

    if c["total_cost"] is None:
        return (f"{d}: you'd pay about {c['avg_price'] * 100:.1f}¢/share, fee ${c['fee']:.2f}. "
                f"Trade cost can't be measured: no bids{note}")

    return (f"{d}: trade cost ${c['cost_dollars']:.2f} + fee ${c['fee']:.2f} "
            f"= ${c['total_cost']:.2f} ({c['total_pct']:.1%}){note}")

def cost_per_share(c):
    """Total cost (trade cost + fee) spread over the shares you actually keep, in dollars per share.
    `c` is one entry of report["costs"]. Returns None when it can't be measured."""
    # No midpoint (no bids) means no total cost, and with no shares there is nothing to divide by.
    if c["total_cost"] is None or c["shares_net"] <= 0:
        return None
    # Divide by shares_net, not shares: the fee is taken out of the shares you receive.
    return c["total_cost"] / c["shares_net"]

def similar_line(label, s):
    """One card line for a similar-market record. `s` is similar_record's dict, or None."""
    if s is None:
        return f"{label}: not available"

    lo, hi = s["bucket"]
    where = f"markets priced {lo:.0%}-{hi:.0%}"    

    if not s["enough"]:
        return f"{label} ({where}): not enough similar markets (only {s['n']})"

    ilo, ihi = s["interval"]
    # Only a flipped (NO) record has "side" and "hits".
    side = s.get("side", "yes").upper()
    hits = s.get("hits", s["yes"])
    return f"{label} ({where}): {hits} of {s['n']} resolved {side} ({s['rate']:.1%}, 95% range {ilo:.1%} to {ihi:.1%})"
