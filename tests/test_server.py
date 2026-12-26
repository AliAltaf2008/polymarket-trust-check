"""Tests for server.py, the FastAPI layer. Nothing here uses the internet or the real database."""
import importlib
import sqlite3

import httpx
import pytest

from trustcheck.db import init_db, upsert_record

LINK = "https://polymarket.com/event/big-event"


def raw_market(slug, **overrides):
    """One market the way Polymarket's API sends it: lists arrive as JSON text."""
    return {"slug": slug, "question": f"Will {slug} happen?", "clobTokenIds": f'["{slug}-yes", "{slug}-no"]',
            "outcomes": '["Yes", "No"]', "outcomePrices": '["0.03", "0.97"]', "volumeNum": 90_000,
            "feesEnabled": False, "endDate": "2030-01-01T00:00:00Z", "description": "The rules.",
            **overrides}


def raw_book(bid, ask):
    return {"bids": [{"price": str(bid), "size": "100000"}], "asks": [{"price": str(ask), "size": "100000"}],
            "tick_size": "0.01", "min_order_size": "5"}


EVENT = {"title": "The Big Event", "markets": [raw_market("small", volumeNum=500), raw_market("big")]}
BOOKS = {"big-yes": raw_book(0.02, 0.04), "big-no": raw_book(0.96, 0.98)}


def http_error(status):
    request = httpx.Request("GET", "https://example.com")
    return httpx.HTTPStatusError("error", request=request, response=httpx.Response(status, request=request))


@pytest.fixture
def server(monkeypatch, tmp_path):
    # Imported here, not at the top, so the rest of the suite still runs until server.py exists.
    module = importlib.import_module("server")
    # Start empty, so one test's data is never reused by the next.
    module.book_cache.clear()
    module.event_cache.clear()

    # A small real database file: 2 YES and 48 NO, all priced at 3 cents.
    path = tmp_path / "test.db"
    conn = sqlite3.connect(path)
    init_db(conn)
    for i in range(50):
        upsert_record(conn, {"id": str(i), "ref_price": 0.03, "winner": "Yes" if i < 2 else "No"})
    conn.execute("UPDATE markets SET ref_price_90 = ref_price")      # the test market ends in 2030
    conn.commit()
    conn.commit()
    conn.close()

    # Replace the three things that would reach outside: the event, the order book and the database.
    monkeypatch.setattr(module, "fetch_event_by_slug", lambda slug: EVENT)
    monkeypatch.setattr(module, "fetch_order_book", lambda token: BOOKS[token])
    monkeypatch.setattr(module, "get_connection", lambda: sqlite3.connect(path))
    return module


@pytest.fixture
def client(server):
    from fastapi.testclient import TestClient
    return TestClient(server.app)


def get_report(client, **overrides):
    params = {"event": "big-event", "market": "big", "amount": 100, **overrides}
    return client.get("/report", params={k: v for k, v in params.items() if v is not None})


# ---------- GET /markets ----------

def test_markets_lists_the_event_with_the_highest_volume_first(client):
    response = client.get("/markets", params={"url": LINK})
    assert response.status_code == 200
    body = response.json()
    assert body["event"] == "big-event"
    assert body["title"] == "The Big Event"
    assert body["markets"] == [
        {"slug": "big", "question": "Will big happen?", "name": "Will big happen?", "image": None,
         "yes_price": 0.03, "volume": 90_000},
        {"slug": "small", "question": "Will small happen?", "name": "Will small happen?", "image": None,
         "yes_price": 0.03, "volume": 500},
    ]


def first_market(client, server, monkeypatch, **overrides):
    monkeypatch.setattr(server, "fetch_event_by_slug", lambda slug: {"markets": [raw_market("big", **overrides)]})
    return client.get("/markets", params={"url": LINK}).json()["markets"][0]


def test_markets_uses_the_short_name_when_there_is_one(client, server, monkeypatch):
    assert first_market(client, server, monkeypatch, groupItemTitle="Gavin Newsom")["name"] == "Gavin Newsom"


@pytest.mark.parametrize("fields, expected", [
    ({"icon": "https://x.com/icon.png", "image": "https://x.com/image.png"}, "https://x.com/icon.png"),
    ({"icon": "", "image": "https://x.com/image.png"}, "https://x.com/image.png"),
    ({"icon": None, "image": None}, None),
    ({"icon": "javascript:alert(1)"}, None),        # only a normal web address is passed on
])
def test_markets_gives_the_picture_if_there_is_a_usable_one(client, server, monkeypatch, fields, expected):
    assert first_market(client, server, monkeypatch, **fields)["image"] == expected


def test_markets_copes_with_an_event_that_has_no_title(client, server, monkeypatch):
    monkeypatch.setattr(server, "fetch_event_by_slug", lambda slug: {"markets": [raw_market("big")]})
    assert client.get("/markets", params={"url": LINK}).json()["title"] == ""


def test_markets_gives_no_price_when_polymarket_sends_none(client, server, monkeypatch):
    event = {"markets": [raw_market("big", outcomePrices=None)]}
    monkeypatch.setattr(server, "fetch_event_by_slug", lambda slug: event)
    assert client.get("/markets", params={"url": LINK}).json()["markets"][0]["yes_price"] is None


def test_markets_rejects_a_link_from_another_site(client):
    response = client.get("/markets", params={"url": "https://example.com/event/x"})
    assert response.status_code == 400
    assert "polymarket" in response.json()["detail"]


SPORTS_EVENT = {**EVENT, "tags": [{"label": "NFL"}, {"label": "Sports"}]}


def test_sports_events_are_refused_even_with_a_normal_link(client, server, monkeypatch):
    monkeypatch.setattr(server, "fetch_event_by_slug", lambda slug: SPORTS_EVENT)
    # The second request uses the saved event, and must be refused too.
    for response in (client.get("/markets", params={"url": LINK}), get_report(client)):
        assert response.status_code == 400
        assert "doesn't cover sports" in response.json()["detail"]


@pytest.mark.parametrize("tags", [None, [], [{"label": "Politics"}], [{"label": None}, {}]])
def test_other_events_are_not_mistaken_for_sports(client, server, monkeypatch, tags):
    monkeypatch.setattr(server, "fetch_event_by_slug", lambda slug: {**EVENT, "tags": tags})
    assert client.get("/markets", params={"url": LINK}).status_code == 200


def test_markets_needs_a_url(client):
    assert client.get("/markets").status_code == 422


# ---------- GET /report ----------

def test_report_gives_the_cost_for_the_amount_asked(client):
    response = get_report(client, amount=250)
    assert response.status_code == 200
    body = response.json()
    assert body["question"] == "Will big happen?"
    assert body["side"] == "yes"                       # the default
    assert [c["dollars"] for c in body["costs"]] == [250]
    assert body["mid"] == pytest.approx(0.03)
    assert body["rules"] == "The rules."


def test_report_includes_the_break_even_chance(client):
    # No fee and every share bought at 4 cents, so break-even is 4%.
    assert get_report(client).json()["costs"][0]["break_even"] == pytest.approx(0.04)


def test_report_for_no_uses_the_no_book_and_the_flipped_record(client):
    body = get_report(client, side="no").json()
    assert body["side"] == "no"
    assert body["mid"] == pytest.approx(0.97)
    assert (body["similar_all"]["hits"], body["similar_all"]["n"]) == (48, 50)


@pytest.mark.parametrize("bad", [
    {"amount": 0}, {"amount": -5}, {"amount": 1_000_001}, {"amount": "abc"}, {"amount": "nan"},
    {"amount": None}, {"side": "maybe"}, {"market": None}, {"event": None},
])
def test_report_rejects_bad_input_before_calling_polymarket(client, server, monkeypatch, bad):
    def fail(*args):
        raise AssertionError("Polymarket should not be called for bad input")
    monkeypatch.setattr(server, "fetch_event_by_slug", fail)
    assert get_report(client, **bad).status_code == 422


def test_report_for_an_unknown_market_is_404(client):
    assert get_report(client, market="missing").status_code == 404


# ---------- When Polymarket has a problem ----------

@pytest.mark.parametrize("path", ["/markets", "/report"])
@pytest.mark.parametrize("error, status", [
    (http_error(404), 404),                          # no such event
    (http_error(500), 502),                          # Polymarket is broken, not us
    (httpx.ConnectError("no connection"), 502),
])
def test_polymarket_errors_become_clear_statuses(client, server, monkeypatch, path, error, status):
    def fail(slug):
        raise error
    monkeypatch.setattr(server, "fetch_event_by_slug", fail)
    response = client.get("/markets", params={"url": LINK}) if path == "/markets" else get_report(client)
    assert response.status_code == status


def test_a_failed_order_book_is_502(client, server, monkeypatch):
    def fail(token):
        raise httpx.ConnectError("no connection")
    monkeypatch.setattr(server, "fetch_order_book", fail)
    assert get_report(client).status_code == 502


# ---------- The order-book cache ----------

@pytest.fixture
def clock(server, monkeypatch):
    """A clock the test moves by hand, so nothing has to wait 10 real seconds."""
    now = {"seconds": 1000.0}
    monkeypatch.setattr(server, "monotonic", lambda: now["seconds"])
    return now


@pytest.fixture
def fetched(server, monkeypatch):
    """The tokens whose order book was really fetched, in order."""
    tokens = []

    def fetch(token):
        tokens.append(token)
        return BOOKS[token]
    monkeypatch.setattr(server, "fetch_order_book", fetch)
    return tokens


def test_a_book_is_reused_for_a_few_seconds_even_for_another_amount(client, clock, fetched):
    get_report(client, amount=100)
    clock["seconds"] += 9
    body = get_report(client, amount=500).json()
    assert fetched == ["big-yes"]
    assert body["costs"][0]["dollars"] == 500      # the book is reused, not the old answer


def test_a_book_is_fetched_again_once_it_is_10_seconds_old(client, clock, fetched):
    get_report(client)
    clock["seconds"] += 10
    get_report(client)
    assert fetched == ["big-yes", "big-yes"]


def test_yes_and_no_books_are_kept_apart(client, clock, fetched):
    get_report(client, side="yes")
    assert get_report(client, side="no").json()["mid"] == pytest.approx(0.97)
    assert fetched == ["big-yes", "big-no"]


def test_a_failed_fetch_is_not_saved(client, server, monkeypatch, clock):
    def fail(token):
        raise httpx.ConnectError("no connection")
    monkeypatch.setattr(server, "fetch_order_book", fail)
    assert get_report(client).status_code == 502
    monkeypatch.setattr(server, "fetch_order_book", lambda token: BOOKS[token])
    assert get_report(client).status_code == 200


@pytest.fixture
def events_fetched(server, monkeypatch):
    """The event slugs that were really fetched, in order."""
    slugs = []

    def fetch(slug):
        slugs.append(slug)
        return EVENT
    monkeypatch.setattr(server, "fetch_event_by_slug", fetch)
    return slugs


def test_markets_and_report_share_one_event_for_a_minute(client, clock, events_fetched):
    client.get("/markets", params={"url": LINK})
    clock["seconds"] += 59
    get_report(client)
    assert events_fetched == ["big-event"]


def test_an_event_is_fetched_again_once_it_is_a_minute_old(client, clock, events_fetched):
    get_report(client)
    clock["seconds"] += 60
    get_report(client)
    assert events_fetched == ["big-event", "big-event"]


def test_the_book_is_refreshed_while_the_event_is_still_saved(client, clock, events_fetched, fetched):
    get_report(client)
    clock["seconds"] += 30
    get_report(client)
    assert events_fetched == ["big-event"]
    assert fetched == ["big-yes", "big-yes"]


def test_different_events_are_kept_apart(client, clock, events_fetched):
    get_report(client, event="one")
    get_report(client, event="two")
    assert events_fetched == ["one", "two"]


def test_expired_books_are_dropped(client, server, clock, fetched):
    get_report(client, side="yes")
    clock["seconds"] += 11
    get_report(client, side="no")
    assert list(server.book_cache) == ["big-no"]


# ---------- Nothing gets lost on the way out ----------

@pytest.mark.parametrize("side", ["yes", "no"])
def test_report_sends_every_field_build_report_makes(client, server, monkeypatch, side):
    # A Pydantic response model silently drops any field it doesn't list. This catches that.
    made = {}
    real = server.build_report

    def spy(*args, **kwargs):
        made.update(real(*args, **kwargs))
        return dict(made)
    monkeypatch.setattr(server, "build_report", spy)
    body = get_report(client, side=side).json()
    assert set(made) <= set(body)
    for part in ("rating", "similar_all", "similar_no_recurring"):
        assert set(made[part]) <= set(body[part])
    assert set(made["costs"][0]) <= set(body["costs"][0])
