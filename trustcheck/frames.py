import json
import pandas as pd
import numpy as np

from trustcheck.ingest import is_recurring
from trustcheck.stats import MIN_SAMPLE, PRICE_COLUMNS, bucket_bounds, bucket_index, wilson_interval

MARKETS_QUERY = """
SELECT id, event_id, {column} AS ref_price, winner, tags
FROM markets
WHERE winner IS NOT NULL AND {column} IS NOT NULL

"""

def _tags_are_recurring(tags):
    if pd.isna(tags):
        return False
    return is_recurring(json.loads(tags))

def load_markets_frame(conn, days=7):
    df = pd.read_sql_query(MARKETS_QUERY.format(column=PRICE_COLUMNS[days]), conn)

    df["yes"] = df["winner"] == "Yes"

    df["recurring"] = df["tags"].map(_tags_are_recurring).astype(bool)
    df["bucket"] = df["ref_price"].map(bucket_index).astype(int)

    return df.drop(columns=["winner", "tags"])

def similar_record_frame(df, price, exclude_recurring=False):
    target = bucket_index(price)

    mask = df["bucket"] == target
    if exclude_recurring:
        mask = mask & ~df["recurring"]

    similar = df[mask]
    n = len(similar)
    #Casting int turns a NumPy number into a normal Python one
    yes = int(similar["yes"].sum())

    if n==0:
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

def event_interval(df, price, exclude_recurring=False, n_resamples=10_000, seed=0):
    mask = df["bucket"] == bucket_index(price)
    if exclude_recurring:
        mask = mask & ~df["recurring"]

    events = df[mask].groupby("event_id")["yes"].agg(["sum", "count"])

    n_events = len(events)
    if n_events == 0:
        return None
    
    yes = events["sum"].to_numpy()
    markets = events["count"].to_numpy()

    rng = np.random.default_rng(seed)
    draws = rng.integers(0, n_events, size=(n_resamples, n_events))

    rates = yes[draws].sum(axis=1) / markets[draws].sum(axis=1)

    low, high = np.percentile(rates, [2.5, 97.5])
    return float(low), float(high)