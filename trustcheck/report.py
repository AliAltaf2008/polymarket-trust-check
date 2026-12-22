from trustcheck.orderbook import book_flags, fee_schedule_for, trade_cost
from trustcheck.stats import similar_record
import math

TRADE_SIZES = (100, 500, 1000)
MAX_AMOUNT= 1_000_000

def sample_volume_floor(conn):
    """Smallest volume among the markets the similar-market record uses, or None if there are none."""
    # Same filter as similar_record, so the floor describes exactly the markets being compared.
    # Read from the database rather than hard-coded, so it stays right after another ingest.
    # MIN() skips NULLs and gives NULL (None in Python) when no rows match.
    row = conn.execute(
        "SELECT MIN(volume) FROM markets WHERE winner IS NOT NULL AND ref_price IS NOT NULL"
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

def build_report(market, book, conn, amounts= TRADE_SIZES):
    amounts = [validate_amount(a) for a in amounts]
    schedule = fee_schedule_for(market)


    costs = [dict(trade_cost(book, d, schedule), dollars = d) for d in amounts]

    mid = costs[0]["mid"]
    spread = costs[0]["spread"]

    if mid is not None:
        similar_all = similar_record(conn, mid)
        similar_no_recurring = similar_record(conn, mid, exclude_recurring=True)
    else:
        similar_all = None
        similar_no_recurring = None

    return {
        "question": market.get("question"),
        "slug": market.get("slug"),
        "mid": mid,
        "spread": spread,
        "tick_size": book["tick_size"],
        "fee_schedule": schedule,
        "costs": costs,
        "similar_all": similar_all,
        "similar_no_recurring": similar_no_recurring,
        "flags": book_flags(book),
        "volume": _market_volume(market),
        "sample_floor": sample_volume_floor(conn),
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
    return f"{label} ({where}): {s['yes']} of {s['n']} resolved YES ({s['rate']:.1%}, 95% range {ilo:.1%} to {ihi:.1%})"
