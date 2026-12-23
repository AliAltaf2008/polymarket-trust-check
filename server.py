import json
from typing import Annotated, Literal

import httpx
from fastapi import FastAPI, HTTPException, Query

from trustcheck.api import fetch_event_by_slug, fetch_order_book
from trustcheck.db import get_connection
from trustcheck.lookup import candidate_markets, choosable, parse_polymarket_url, token_for_side
from trustcheck.orderbook import parse_book
from trustcheck.report import MAX_AMOUNT, break_even, build_report

app = FastAPI(title="PolyChecker API")


def ask_polymarket(fetch, arg):
    """Run one Polymarket request and turn its errors into clear status codes."""
    try:
        return fetch(arg)
    except httpx.HTTPStatusError as e:
        # Polymarket answered, but with an error code.
        if e.response.status_code == 404:
            raise HTTPException(status_code=404, detail="Polymarket has nothing at that link")
        raise HTTPException(status_code=502, detail="Polymarket returned an error")
    except httpx.RequestError:
        # Polymarket never answered: no connection, or it took too long.
        raise HTTPException(status_code=502, detail="Couldn't reach Polymarket")


def yes_price(m):
    """The YES price, or None if Polymarket didn't send a usable one."""
    try:
        return float(json.loads(m["outcomePrices"])[0])
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def market_option(m):
    """The four things the website's market list needs."""
    return {
        "slug": m["slug"],
        "question": m["question"],
        "yes_price": yes_price(m),
        "volume": float(m.get("volumeNum") or 0),
    }


@app.get("/markets")
def markets(url: str):
    try:
        event_slug, market_slug = parse_polymarket_url(url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    event = ask_polymarket(fetch_event_by_slug, event_slug)

    try:
        found = choosable(candidate_markets(event, market_slug))
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    return {"event": event_slug, "markets": [market_option(m) for m in found]}

@app.get("/report")
def report(
    event: str,
    market: str,
    amount: Annotated[float, Query(gt=0, le=MAX_AMOUNT)],
    side: Literal["yes", "no"] = "yes"
):
    event_data = ask_polymarket(fetch_event_by_slug, event)

    try:
        chosen = candidate_markets(event_data, market)[0]
        token = token_for_side(chosen, side)
    except ValueError as e:
        raise HTTPException(status_code=404, detail = str(e))

    book = parse_book(ask_polymarket(fetch_order_book, token))

    conn = get_connection()
    try:
        result = build_report(chosen, book, conn, amounts=[amount], side=side)
    finally:
        conn.close()

    for cost in result["costs"]:
        cost["break_even"] = break_even(cost)

    return result
    
