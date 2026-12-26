import math
import bisect
import json
from trustcheck.ingest import is_recurring
BUCKET_EDGES = [0.0, 0.01, 0.05, 0.10, 0.20, 0.30, 0.50, 0.60, 0.70, 1.0]
NUM_BUCKETS = len(BUCKET_EDGES) - 1
MIN_SAMPLE = 30

# Days before the scheduled end -> the column holding the YES price at that time.
PRICE_COLUMNS = {7: "ref_price", 30: "ref_price_30", 90: "ref_price_90"}

def wilson_interval(successes, n, z=1.96):
    if n<= 0:
        raise ValueError("n must be at least one")
    if successes < 0 or successes > n:
        raise ValueError("successes must be within 0 and n")

    #Observed rate
    p = successes / n

    z2 = z * z

    denominator = 1 + z2 / n

    #Center is not exactly at p and is pulled towards 0.5 so it does not claim certainty at 0% or 100%
    center = (p + z2 / (2* n)) / denominator
    half_width = z * math.sqrt(p * (1-p) / n+ z2 / (4 * n * n)) / denominator

    low = max(0.0, center - half_width)
    high = min(1.0, center + half_width)
    return low, high

def bucket_index(price):
    """Return which bucket a price falls into"""

    #Price exactly at the edge will go in the upper bucket
    
    #Bad Inputs/Values
    if not (0.0 <= price <= 1.0):
        raise ValueError(f"Price must be in between 0 and 1 and {price} was given")

    #bisect_right counts how many edges are <=price then subtracting 1 from the number of edge cases the price is greater than decides the bucket number
    index = bisect.bisect_right(BUCKET_EDGES, price) - 1

    #Ensure that index is not out of range of the buckets
    return min(index, NUM_BUCKETS - 1)

def bucket_bounds(index):
    if not (0 <= index < NUM_BUCKETS):
        raise ValueError(f"bucket index must be 0 to {NUM_BUCKETS-1}, got {index}")
    return BUCKET_EDGES[index], BUCKET_EDGES[index+1]

def similar_record(conn, price, exclude_recurring = False, days = 7):
    target = bucket_index(price)
    column = PRICE_COLUMNS[days]

    rows = conn.execute(
        f"SELECT {column}, winner, tags FROM markets "
        f"WHERE winner IS NOT NULL AND {column} IS NOT NULL"
    ).fetchall()

    n = 0
    yes = 0
    for ref_price, winner, tags in rows:
        if bucket_index(ref_price) != target:
            continue

        if exclude_recurring and tags is not None:
            if is_recurring(json.loads(tags)):
                continue
        n += 1
        if winner == "Yes":
            yes+=1

    if n == 0:
        rate = None
        interval = None
    else: 
        rate = yes / n
        interval = wilson_interval(yes, n)

    return {
        "bucket": bucket_bounds(target),
        "n": n,
        "yes": yes,
        "rate": rate,
        "interval": interval,
        "enough": n >= MIN_SAMPLE,
    }


def flip_record(record):
    """Turn a YES record into the matching NO record: 9 of 276 YES becomes 267 of 276 NO."""
    lo, hi = record["bucket"]
    flipped = {
        **record,                        # "yes" stays the true YES count
        "side": "no",
        "hits": record["n"] - record["yes"],
        # The ends swap: YES at 1-5% is NO at 95-99%.
        "bucket": (1 - hi, 1 - lo),
    }
    # An empty bucket has no rate or interval to flip.
    if record["n"] > 0:
        ilo, ihi = record["interval"]
        flipped["rate"] = 1 - record["rate"]
        flipped["interval"] = (1 - ihi, 1 - ilo)
    return flipped
