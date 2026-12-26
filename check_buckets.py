"""Print the similar_record table for a few reference prices.

Usage (from the project root):
    python check_buckets.py          the 7-day record
    python check_buckets.py 30       prices from 30 days before the scheduled end (or 90)
"""
import sys

from trustcheck.db import get_connection
from trustcheck.frames import event_interval, load_markets_frame
from trustcheck.stats import MIN_SAMPLE, bucket_index, similar_record

# One price inside each bucket we want to look at.
PRICES = [0.002, 0.03, 0.07, 0.15, 0.25, 0.40, 0.55, 0.65, 0.80]


def pct(x):
    """0.123 -> '12.3%'. Shows '-' for None (an empty bucket has no rate)."""
    return "-" if x is None else f"{x:.1%}"


# get_connection() opens the same database file the app uses.
conn = get_connection()
days = int(sys.argv[1]) if len(sys.argv) > 1 else 7
df = load_markets_frame(conn, days)      # the same markets as a DataFrame, for the event range

# The header row. ">8" means "right-align in 8 characters", so the columns line up.
print(f"{'price':>6} {'bucket':>11} {'set':>8} {'n':>4} {'yes':>4} {'rate':>6} {'95% interval':>16} {'events':>6} {'event range':>16}  n>={MIN_SAMPLE}")

for price in PRICES:
    # Each price is checked twice: all markets, then without recurring ones.
    for label, exclude in [("all", False), ("excl rec", True)]:
        r = similar_record(conn, price, exclude_recurring=exclude, days=days)

        low, high = r["bucket"]                       # unpack the (low, high) pair
        if r["interval"] is None:
            interval = "-"
        else:
            interval = f"{pct(r['interval'][0])} to {pct(r['interval'][1])}"

        # The same bucket again, but resampling whole events instead of assuming every market is independent.
        rows = df[df["bucket"] == bucket_index(price)]
        if exclude:
            rows = rows[~rows["recurring"]]
        events = rows["event_id"].nunique()
        by_event = event_interval(df, price, exclude_recurring=exclude)
        event_range = "-" if by_event is None else f"{pct(by_event[0])} to {pct(by_event[1])}"

        print(f"{price:>6} {f'{low:.2f}-{high:.2f}':>11} {label:>8} {r['n']:>4} {r['yes']:>4} "
              f"{pct(r['rate']):>6} {interval:>16} {events:>6} {event_range:>16}  {'yes' if r['enough'] else 'NO'}")

conn.close()
