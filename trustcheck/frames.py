import json
import pandas as pd

from trustcheck.ingest import is_recurring
from trustcheck.stats import MIN_SAMPLE, bucket_bounds, bucket_index, wilson_interval

MARKETS_QUERY = """
SELECT id, event_id, ref_price, winner, tags
FROM markets
WHERE winner IS NOT NULL AND ref_price IS NOT NULL

"""

def _tags_are_recurring(tags):
    if pd.isna(tags):
        return False
    return is_recurring(json.loads(tags))

def load_markets_frame(conn):
    df = pd.read_sql_query(MARKETS_QUERY, conn)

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

