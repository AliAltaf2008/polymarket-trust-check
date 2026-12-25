"""Do small markets' prices behave like big markets' prices?

Run from the project folder:   python -m small_market_test.analyze

THE RULE (written before any small-market data was collected)
Small = $1,000 to $42,600 of volume. Big = $42,600 to $500,000. Over $500,000 is reported
separately, because the first look on Dec 24 already showed that group behaving oddly.

Three checks, small minus big:
  1. YES gap: YES rate minus average price. Are YES prices too high or too low overall?
  2. Favourite gap: the same, for whichever side is over 50c. Catches errors that cancel in (1),
     such as long shots being overpriced on both the YES and NO side.
  3. Each price bucket's YES rate, which is the number the app shows.

DIFFERENT     if check 1 or 2 has a range that excludes 0, or any bucket's range excludes 0.
SAME          if nothing is different AND the ranges for 1 and 2 fit inside +/-5 points.
INCONCLUSIVE  otherwise: no difference seen, but the ranges are too wide to rule one out.

Several checks mean more chances of a fluke, so ranges are wider than 95%: 97.5% for checks 1-2,
and 99.4% for each of the 8 buckets.
"""
import bisect
import json
import math
import os
import sqlite3
import sys

import numpy as np
import pandas as pd

from trustcheck.ingest import is_recurring
from trustcheck.stats import wilson_interval

TEST_DB = "data/small_market_prices.db"
SMALL_MAX, BIG_MAX = 42_600, 500_000
MARGIN = 5.0
BUCKET_Z = 2.73            # 99.4% range
MIN_BUCKET = 30
# The app's buckets on Dec 24, when the rule was fixed. The app has since split 50-70% in two, and
# using its new buckets here would change the test after the fact.
EDGES = [0.0, 0.01, 0.05, 0.10, 0.20, 0.30, 0.50, 0.70, 1.0]
NUM_BUCKETS = len(EDGES) - 1
BANDS = [1_000, 5_000, 10_000, 20_000, 42_600, 100_000, 500_000, math.inf]


def bucket_index(price):
    return min(bisect.bisect_right(EDGES, price) - 1, NUM_BUCKETS - 1)


def bucket_bounds(index):
    return EDGES[index], EDGES[index + 1]


def load(path=TEST_DB):
    conn = sqlite3.connect(path)
    df = pd.read_sql_query(
        "SELECT id, event_id, volume, ref_price, winner, tags, end_date FROM markets "
        "WHERE winner IS NOT NULL AND ref_price IS NOT NULL", conn)
    conn.close()
    return prepare(df)


def prepare(df):
    df = df.copy()
    df["event_id"] = df["event_id"].fillna(df["id"])
    df["yes"] = (df["winner"] == "Yes").astype(float)
    df["bucket"] = df["ref_price"].map(bucket_index)
    df["year"] = df["end_date"].str[:4]
    df["recurring"] = df["tags"].map(lambda t: is_recurring(json.loads(t)) if t else False)
    # Points above or below what the price implied. 100 = one full market.
    df["yes_gap"] = 100 * (df["yes"] - df["ref_price"])
    # Flip the sign when NO is the favourite, so + always means "favourites won more than priced".
    df["fav_gap"] = df["yes_gap"] * np.sign(df["ref_price"] - 0.5)
    return df


def resampled_means(df, column, rng, n=10_000):
    """Mean of a column, with whole events redrawn at random (same idea as event_interval)."""
    events = df.groupby("event_id")[column].agg(["sum", "count"])
    sums, sizes = events["sum"].to_numpy(), events["count"].to_numpy()
    out = np.empty(n)
    for start in range(0, n, 500):     # in blocks, to keep memory small
        draws = rng.integers(0, len(events), size=(500, len(events)))
        out[start:start + 500] = sums[draws].sum(axis=1) / sizes[draws].sum(axis=1)
    return out


def gap_difference(small, big, column, level=97.5, seed=0):
    rng = np.random.default_rng(seed)
    draws = resampled_means(small, column, rng) - resampled_means(big, column, rng)
    tail = (100 - level) / 2
    low, high = np.percentile(draws, [tail, 100 - tail])
    return small[column].mean() - big[column].mean(), low, high


def rate_difference(yes_s, n_s, yes_b, n_b, z=BUCKET_Z):
    """Range for the difference of two rates, built from their Wilson ranges (Newcombe's method)."""
    p_s, p_b = yes_s / n_s, yes_b / n_b
    (lo_s, hi_s), (lo_b, hi_b) = wilson_interval(yes_s, n_s, z), wilson_interval(yes_b, n_b, z)
    diff = p_s - p_b
    low = diff - math.sqrt((p_s - lo_s) ** 2 + (hi_b - p_b) ** 2)
    high = diff + math.sqrt((hi_s - p_s) ** 2 + (p_b - lo_b) ** 2)
    return 100 * diff, 100 * low, 100 * high


def compare(small, big, show=True):
    say = print if show else (lambda *a: None)
    say(f"  {len(small)} small markets, {len(big)} bigger markets")
    different, tight = [], True
    for column, name in [("yes_gap", "YES gap"), ("fav_gap", "Favourite gap")]:
        diff, low, high = gap_difference(small, big, column)
        if low > 0 or high < 0:
            different.append(name)
        tight = tight and low > -MARGIN and high < MARGIN
        say(f"  {name:<14} small {small[column].mean():+5.1f}  bigger {big[column].mean():+5.1f}  "
            f"difference {diff:+5.1f} ({low:+.1f} to {high:+.1f})")
    say("  bucket      small          bigger         difference")
    for b in range(NUM_BUCKETS):
        s, g = small[small["bucket"] == b], big[big["bucket"] == b]
        lo, hi = bucket_bounds(b)
        label = f"{100*lo:.0f}-{100*hi:.0f}%"
        if min(len(s), len(g)) < MIN_BUCKET:
            say(f"  {label:<8} too few ({len(s)} and {len(g)})")
            continue
        diff, low, high = rate_difference(int(s["yes"].sum()), len(s), int(g["yes"].sum()), len(g))
        flag = low > 0 or high < 0
        if flag:
            different.append(label)
        say(f"  {label:<8} {100*s['yes'].mean():5.1f}% of {len(s):<5} {100*g['yes'].mean():5.1f}% of "
            f"{len(g):<5} {diff:+5.1f} ({low:+.1f} to {high:+.1f}){'  <-- different' if flag else ''}")
    verdict = "DIFFERENT" if different else "SAME" if tight else "INCONCLUSIVE"
    say(f"  => {verdict}" + (f" ({', '.join(different)})" if different else ""))
    return verdict


def check_new_prices(df, app_db="data/trustcheck.db"):
    """Compare prices from the new address with the app's record, for markets in both."""
    conn = sqlite3.connect(f"file:{app_db}?mode=ro", uri=True)     # read-only
    old = pd.read_sql_query("SELECT id, ref_price AS old, winner AS old_winner FROM markets "
                            "WHERE ref_price IS NOT NULL AND winner IS NOT NULL", conn)
    conn.close()
    both = df.merge(old, on="id")
    print(f"\nNEW PRICES AGAINST THE APP'S RECORD: {len(both)} markets in both")
    if len(both):
        off = 100 * (both["ref_price"] - both["old"])
        same_bucket = (both["bucket"] == both["old"].map(bucket_index)).mean()
        print(f"  typical difference {off.abs().median():.2f}c, average {off.mean():+.2f}c, "
              f"within 2c: {100 * (off.abs() <= 2).mean():.0f}%, same bucket: {100 * same_bucket:.0f}%, "
              f"same winner: {100 * (both['winner'] == both['old_winner']).mean():.0f}%")


def main(path=TEST_DB):
    df = load(path)
    print(f"{len(df)} markets from {df['event_id'].nunique()} events\n\nBY VOLUME BAND (95% ranges)")
    rng = np.random.default_rng(1)
    for lo, hi in zip(BANDS, BANDS[1:]):
        part = df[(df["volume"] >= lo) & (df["volume"] < hi)]
        if len(part) < MIN_BUCKET:
            print(f"  ${lo:>9,}+  too few ({len(part)})")
            continue
        cells = []
        for column in ("yes_gap", "fav_gap"):
            low, high = np.percentile(resampled_means(part, column, rng), [2.5, 97.5])
            cells.append(f"{part[column].mean():+5.1f} ({low:+.1f} to {high:+.1f})")
        print(f"  ${lo:>9,}+  n {len(part):<5} YES gap {cells[0]:<24} favourite gap {cells[1]}")

    print("\nDROPPED FOR HAVING NO USABLE PRICE (a much higher share in small markets would skew the test)")
    conn = sqlite3.connect(path)
    for lo, hi in zip(BANDS, BANDS[1:]):
        kept, missing = conn.execute(
            "SELECT SUM(kept), SUM(no_ref_price) FROM cells WHERE volume_min >= ? AND volume_min < ?",
            (lo - 1, min(hi, 1e15) - 1)).fetchone()
        if kept is not None and kept + missing:
            print(f"  ${lo:>9,}+  {100 * missing / (kept + missing):.0f}% of {kept + missing}")
    conn.close()

    if os.path.exists("data/trustcheck.db"):
        check_new_prices(df)

    small = df[df["volume"] < SMALL_MAX]
    big = df[(df["volume"] >= SMALL_MAX) & (df["volume"] < BIG_MAX)]
    print("\nMAIN TEST: small against $42,600-500,000")
    verdict = compare(small, big)

    print("\nSECOND TEST: small against everything over $42,600 (what the app's record holds)")
    compare(small, df[df["volume"] >= SMALL_MAX])

    print("\nDOES THE MAIN RESULT HOLD IN PARTS OF THE DATA?")
    parts = {"no recurring series": ~df["recurring"]}
    parts.update({year: df["year"] == year for year in sorted(df["year"].dropna().unique())})
    for name, mask in parts.items():
        s, g = small[mask[small.index]], big[mask[big.index]]
        if min(len(s), len(g)) < 100:
            continue
        for column in ("yes_gap", "fav_gap"):
            diff, low, high = gap_difference(s, g, column, level=95)
            print(f"  {name:<20} {column}: {diff:+5.1f} ({low:+.1f} to {high:+.1f})")
    print(f"\nVERDICT: {verdict}")
    return verdict


if __name__ == "__main__":
    main(*sys.argv[1:])
