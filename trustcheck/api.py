import time
from urllib.parse import quote
import httpx

GAMMA_KEYSET_URL = "https://gamma-api.polymarket.com/markets/keyset"
PRICES_URL = "https://data-api.polymarket.com/v2/prices-history"
CLOB_BOOK_URL = "https://clob.polymarket.com/book"
GAMMA_EVENT_URL = "https://gamma-api.polymarket.com/events/slug/"

# One shared client keeps its connections open, so each request skips setting up a new secure
# connection. It is safe to use from several threads at once.
client = httpx.Client(timeout=30)


def fetch_order_book(token_id):
    """Return the raw order book dict for one token (the YES token's id)."""
    return _get_json(CLOB_BOOK_URL, {"token_id": token_id})

def _get_json(url, params, retries=3):
    for attempt in range(retries):
        try:
            response = client.get(url, params=params)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as err:
            status = err.response.status_code
            retryable = status == 429 or status >= 500
            if not retryable or attempt == retries - 1:
                raise
            wait = 2 ** attempt
            print(f"HTTP {status}. Retrying in {wait}s")
            time.sleep(wait)
        except httpx.RequestError as err:
            if attempt == retries - 1:
                raise
            wait = 2**attempt
            print(f"Request failed ({err}). Retrying in {wait}s...")
            time.sleep(wait)

def fetch_price_history(token_id, start_ts, end_ts):
    """One token's prices between two times (at most 15 days apart), as a list of {"t", "p"}.

    Polymarket shut down the old address on the CLOB API on Dec 11, 2026. The new one has no
    "fidelity": the server picks the finest prices it still has, which is every 3 to 12 hours
    for older markets.
    """
    params = {"token_id": token_id, "start": int(start_ts), "end": int(end_ts)}
    # "data" can be null when there is nothing in the window.
    points = _get_json(PRICES_URL, params).get("data") or []

    # A point with resolution_seconds 0 can be the final payout (0 or 1), not a traded price.
    # Renaming to "t" and "p" means nothing else in the project has to change.
    return [{"t": p["timestamp"], "p": float(p["price"])}
            for p in points if p["resolution_seconds"] != 0]

DEFAULT_END_DATE_MIN = "2025-01-01T00:00:00Z"
DEFAULT_END_DATE_MAX = "2026-11-01T00:00:00Z"

def build_page_params(cursor=None, limit=20, volume_min=5000, volume_max = None, end_date_min = DEFAULT_END_DATE_MIN, end_date_max = DEFAULT_END_DATE_MAX):
    params = {
        "closed": "true",
        "limit": limit,
        "order": "volumeNum",
        "ascending": "false",
        "end_date_min": end_date_min,
        "end_date_max": end_date_max,
        "volume_num_min": volume_min,
        "include_tag": "true",
    }

    if volume_max is not None:
        params["volume_num_max"] = volume_max
    if cursor:
        params["after_cursor"] = cursor
    return params

def fetch_resolved_page(cursor=None, limit=20, volume_min=5000, volume_max=None, end_date_min = DEFAULT_END_DATE_MIN, end_date_max=DEFAULT_END_DATE_MAX):
    params = build_page_params(
        cursor=cursor, limit=limit, volume_min=volume_min, volume_max=volume_max,
        end_date_min=end_date_min, end_date_max=end_date_max,
    )
    data = _get_json(GAMMA_KEYSET_URL, params)

    return data["markets"], data.get("next_cursor")


def fetch_event_by_slug(slug):
    return _get_json(GAMMA_EVENT_URL + quote(slug, safe=""), {})