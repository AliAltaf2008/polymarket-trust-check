from urllib.parse import urlparse
import json

VALID_HOSTS = {"polymarket.com", "www.polymarket.com"}

# Shown on the website, so it is written for visitors.
SPORTS_MESSAGE = "PolyChecker doesn't cover sports markets. Try a link to a different kind of market"

def parse_polymarket_url(text):
    text = text.strip()
    if not text:
        raise ValueError("Paste a Polymarket link first")

    if "://" not in text:
        text = "http://" + text

    parsed = urlparse(text)

    if parsed.hostname not in VALID_HOSTS:
        raise ValueError("That isn't a Polymarket link. Copy one from polymarket.com and try again")

    parts = [p for p in parsed.path.split("/") if p]
    # Sports pages have their own addresses, like /sports/nfl/... or /combos/sports/...
    if parts[:1] in (["sports"], ["esports"]) or parts[:2] in (["combos", "sports"], ["combos", "esports"]):
        raise ValueError(SPORTS_MESSAGE)
    if len(parts) < 2 or parts[0] != "event":
        raise ValueError("That link doesn't go to a Polymarket event. "
                         "Open the event on Polymarket and copy its link. It should start with polymarket.com/event/")

    event_slug = parts[1]
    market_slug = parts[2] if len(parts) > 2 else None
    return event_slug, market_slug



def _has_tokens(market):
    """True only if clobTokenIds is JSON text for a non-empty list, like '["123", "456"]'."""
    # The API sends clobTokenIds as a string, so "[]" is truthy even though it holds no tokens.
    # Parsing it is the only way to tell a real list from an empty or broken one.
    try:
        tokens = json.loads(market.get("clobTokenIds"))
    except (TypeError, ValueError):
        # TypeError: the key is missing (None). ValueError: the text isn't valid JSON.
        return False
    return isinstance(tokens, list) and len(tokens) > 0

def candidate_markets(event, market_slug = None):
    markets = event.get("markets") or []

    if market_slug is not None:
        matches = [m for m in markets if m.get("slug") == market_slug]
        if not matches:
            raise ValueError("That market isn't part of this event. Check the link and try again")
        # The link named this market, so fail with a clear message rather than returning
        # something that crashes later when the app tries to read its order book.
        if not _has_tokens(matches[0]):
            raise ValueError("Prices aren't available for that market right now so there's no cost to check")
        return matches

    return [m for m in markets if not m.get("closed") and _has_tokens(m)]


def _volume(markets):
    """Markets trading volume as a number"""
    try:
        return float(markets.get("volumeNum") or 0)
    except (TypeError, ValueError):
        return 0.0

def sort_candidates(markets):
    return sorted(markets, key = _volume, reverse=True)

def choosable(markets):
    """Markets to offer the chooser where it is those that have traded and it goes from highest volume first"""
    traded = [m for m in markets if _volume(m) > 0]
    return sort_candidates(traded or markets)


def token_for_side(market, side):
    """The token id whose order book to read when buying `side` ("yes" or "no")."""
    if side not in ("yes", "no"):
        raise ValueError(f"side must be 'yes' or 'no', got {side!r}")

    tokens = json.loads(market["clobTokenIds"])
    outcomes = json.loads(market.get("outcomes") or "[]")

    # Trust the market's own outcome names when it has them. Otherwise YES is first, NO is second.
    name = side.capitalize()
    position = outcomes.index(name) if name in outcomes else ("yes", "no").index(side)

    if position >= len(tokens):
        raise ValueError(f"Prices aren't available for {side.upper()} in this market so that side can't be checked")
    return tokens[position]
