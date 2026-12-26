from datetime import datetime, timedelta
import json

SPORTS_TAGS = {
    "sports", "nba", "nfl", "mlb", "nhl", "soccer", "basketball",
    "football", "baseball", "hockey", "tennis", "golf", "ufc", "mma",
    "fifa world cup", "epl", "formula 1",
}

def winner(outcomes, prices):
    #Outcomes is a safety check to ensure lists that contain other elements other than yes and no are checked
    if outcomes != ["Yes", "No"]:
        return None

    if len(prices) != 2:
        return None

    yes_price, no_price = prices

    #There exists markets with 0 and 0 etc so these unclear markets should be filtered
    if(yes_price>= 0.99 and no_price <= 0.01):
        return "Yes"
    if(no_price >= 0.99 and yes_price <= 0.01):
        return "No"

    #Leave out the unclear markets
    return None

def is_sports(tag_labels):
    if not tag_labels:
        return False

    label_check = any(label.lower() in SPORTS_TAGS for label in tag_labels)
    return label_check

RECURRING_TAGS = {"recurring", "tweet markets", "weekly", "monthly"}

def is_recurring(tag_labels):
    if not tag_labels:
        return False

    return any(label.lower() in RECURRING_TAGS for label in tag_labels)

def was_disputed(statuses):
    #Checks the status history of the market to ensure that it is not disputed and therefore cause the program to ingest bad data
    if not statuses:
        return False
    return "disputed" in statuses

def nearest_price(history, ref_ts, max_gap=None):
    #history is a list of prices and times so we compare which time is closest to the reference time and output that price
    if not history:
        return None
    closest = min(history, key=lambda point: abs(point["t"] - ref_ts))

    #Reject a price gap that is greater than the max_gap as it is considered as a stale price
    if max_gap is not None and abs(closest["t"] - ref_ts) > max_gap:
        return None

    return closest["p"]

PLACEHOLDER_LOW, PLACEHOLDER_HIGH = 0.49, 0.51

def is_placeholder(history, ref_ts):
    """True if the price at ref_ts looks like a new market's default 50c, not a traded price.

    Two things must both hold:
      1. the price nearest to ref_ts is 49-51c
      2. every earlier price in the history is 49-51c too, or there are no earlier prices
    A market that moved around and landed on 50c is kept.
    """
    price = nearest_price(history, ref_ts)
    if price is None or not (PLACEHOLDER_LOW <= price <= PLACEHOLDER_HIGH):
        return False

    earlier = [point["p"] for point in history if point["t"] <= ref_ts]
    # all() of an empty list is True, which covers "no earlier prices".
    return all(PLACEHOLDER_LOW <= p <= PLACEHOLDER_HIGH for p in earlier)

def reference_time(close_time, days=7):
    close = datetime.fromisoformat(close_time.replace("Z", "+00:00"))

    reference  = close - timedelta(days=days)
    return int(reference.timestamp())


def build_record(raw):
    events = raw.get("events") or []
    tag_objects = raw.get("tags") or []
    #Makes a list that keeps only the labels from the API call
    labels = [t["label"] for t in tag_objects if t.get("label")]

    outcomes = json.loads(raw.get("outcomes") or "[]")
    prices = [float(p) for p in json.loads(raw.get("outcomePrices") or "[]")]
    statuses = json.loads(raw.get("umaResolutionStatuses") or "[]")
    token_ids = json.loads(raw.get("clobTokenIds") or "[]")

    yes_token_id = None
    if "Yes" in outcomes:
        position = outcomes.index("Yes")
        #In the case of malformed data from the API, we return None as the yes_token_id eg. ["No", "Yes"] is malformed data
        if position < len(token_ids):
            yes_token_id = token_ids[position]

    return {
        # id and conditionId must exist so it does not use .get() so its failure is known
        "id": raw["id"],
        "question": raw.get("question"),
        "slug": raw.get("slug"),
        "condition_id": raw["conditionId"],
        "event_id": events[0]["id"] if events else None,
        "end_date": raw.get("endDate"),
        "volume": float(raw.get("volumeNum") or 0),
        "liquidity": float(raw.get("liquidityNum") or 0),
        "closed": bool(raw.get("closed")),
        "close_time": raw.get("umaEndDate"),
        "winner": winner(outcomes, prices),
        "tags": json.dumps(labels),
        "is_sports": is_sports(labels),
        "was_disputed": was_disputed(statuses),
        "yes_token_id": yes_token_id,
        # The date prices are counted back from: the scheduled end, never the actual close.
        "anchor_time": raw.get("endDate"),
        "created_at": raw.get("createdAt"),
    }

def skip_reason(record):
    """Return the first reason to drop a record or return None if it is kept"""

    if record["is_sports"]:
        return "sports"
    if record["winner"] is None:
        return "no_winner"
    if not record["close_time"]:
        return "no_close_time"
    if record["yes_token_id"] is None:
        return "no_token_id"
    if not record["anchor_time"]:
        return "no_end_date"
    if closed_before(record["anchor_time"], record["close_time"]):
        return "closed_early"
    if created_after_price_date(record["anchor_time"], record.get("created_at")):
        return "created_late"

    return None

# A price counts only if it is within this many seconds of the date we want.
MAX_REFERENCE_GAP = 6 * 3600

def created_after_price_date(end_date, created_at, days=7):
    """True if the market was created too late to have a usable price `days` days before its end.

    Checking this first saves a price request that could only come back empty.
    An unknown or unreadable creation date returns False, so the market is still tried.
    """
    try:
        created = datetime.fromisoformat(created_at.replace("Z", "+00:00")[:19] + "+00:00")
    except (AttributeError, ValueError):
        return False
    return created.timestamp() > reference_time(end_date, days) + MAX_REFERENCE_GAP

def closed_before(end_date, close_time, days=7):
    """True if the market had already closed `days` days before its scheduled end.

    Prices are always taken a fixed time before the SCHEDULED end, because that is the only date
    anyone knew in advance. "Will X happen by June 30?" closes early only if X happens, so counting
    back from the actual close would let the result choose the price (look-ahead bias).
    """
    close = datetime.fromisoformat(close_time.replace("Z", "+00:00"))
    return close.timestamp() <= reference_time(end_date, days)
