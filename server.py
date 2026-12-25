import json
from time import monotonic
from typing import Annotated, Literal

import httpx
from fastapi import FastAPI, HTTPException, Query

from trustcheck.api import fetch_event_by_slug, fetch_order_book
from trustcheck.db import get_connection
from trustcheck.ingest import is_sports
from trustcheck.lookup import SPORTS_MESSAGE, candidate_markets, choosable, parse_polymarket_url, token_for_side
from trustcheck.models import MarketList, Report
from trustcheck.orderbook import parse_book
from trustcheck.report import MAX_AMOUNT, break_even, build_report

app = FastAPI(title="PolyChecker API")

# Recent answers from Polymarket: key -> (when it was fetched, the value).
# Order books change constantly, so they are kept only briefly. Questions, rules and fees rarely change.
BOOK_CACHE_SECONDS = 10
EVENT_CACHE_SECONDS = 60
book_cache = {}       # key: token
event_cache = {}      # key: event slug


def ask_polymarket(fetch, arg, not_found):
    """Run one Polymarket request and turn its errors into clear messages. not_found is the one for a 404."""
    try:
        return fetch(arg)
    except httpx.HTTPStatusError as e:
        # Polymarket answered, but with an error code.
        if e.response.status_code == 404:
            raise HTTPException(status_code=404, detail=not_found)
        raise HTTPException(status_code=502, detail="Polymarket is having trouble right now. Try again in a minute")
    except httpx.RequestError:
        # Polymarket never answered: no connection, or it took too long.
        raise HTTPException(status_code=502, detail="Polymarket isn't responding right now. Try again in a minute")


def cached(cache, seconds, key, fetch):
    """The saved value for key if it is recent enough. Otherwise fetch a new one and save it."""
    now = monotonic()

    saved = cache.get(key)
    if saved is not None and now - saved[0] < seconds:
        return saved[1]

    # If this fails it raises, so an error is never saved.
    value = fetch()

    # Drop expired entries, so the cache doesn't keep growing while the server runs.
    for old_key, (fetched_at, _) in list(cache.items()):
        if now - fetched_at >= seconds:
            cache.pop(old_key, None)

    cache[key] = (now, value)
    return value


def get_event(slug):
    """An event and its markets, reusing one fetched in the last minute. Sports events are refused."""
    event = cached(event_cache, EVENT_CACHE_SECONDS, slug,
                   lambda: ask_polymarket(fetch_event_by_slug, slug,
                                          "That event isn't on Polymarket. Check the link and try again"))

    # Some sports events have a normal /event/ link, so the link alone can't rule them out.
    # The database has no sports markets, so there is nothing fair to compare one with.
    labels = [tag["label"] for tag in event.get("tags") or [] if tag.get("label")]
    if is_sports(labels):
        raise HTTPException(status_code=400, detail=SPORTS_MESSAGE)
    return event


def get_book(token):
    """The order book for a token, reusing one fetched in the last few seconds."""
    return cached(book_cache, BOOK_CACHE_SECONDS, token,
                  lambda: parse_book(ask_polymarket(fetch_order_book, token,
                                                    "Prices aren't available for that market right now so there's no cost to check")))


def yes_price(m):
    """The YES price, or None if Polymarket didn't send a usable one."""
    try:
        return float(json.loads(m["outcomePrices"])[0])
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def picture(m):
    """The web address of the market's picture, or None if Polymarket didn't send one."""
    for address in (m.get("icon"), m.get("image")):
        if isinstance(address, str) and address.startswith("https://"):
            return address
    return None


def market_option(m):
    """What the website's market list needs."""
    return {
        "slug": m["slug"],
        "question": m["question"],
        # In an event with several markets this is the short name, like "Gavin Newsom".
        "name": m.get("groupItemTitle") or m["question"],
        "image": picture(m),
        "yes_price": yes_price(m),
        "volume": float(m.get("volumeNum") or 0),
    }


@app.get("/markets")
def markets(url: str) -> MarketList:
    try:
        event_slug, market_slug = parse_polymarket_url(url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    event = get_event(event_slug)

    try:
        found = choosable(candidate_markets(event, market_slug))
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    return {
        "event": event_slug,
        "title": event.get("title") or "",
        "markets": [market_option(m) for m in found],
    }

#The parameters of the fcn report is what the user must put in so fastapi automatically creates boxes, etc for the user input
@app.get("/report")
def report(
    event: str,
    market: str,
    amount: Annotated[float, Query(gt=0, le=MAX_AMOUNT)],
    side: Literal["yes", "no"] = "yes",
) -> Report:
    
    event_data = get_event(event)

    try:
        chosen = candidate_markets(event_data, market)[0]
        token = token_for_side(chosen, side)
    except ValueError as e:
        raise HTTPException(status_code=404, detail = str(e))

    book = get_book(token)

    conn = get_connection()
    try:
        result = build_report(chosen, book, conn, amounts=[amount], side=side)
    finally:
        conn.close()

    for cost in result["costs"]:
        cost["break_even"] = break_even(cost)

    return result
