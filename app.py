from datetime import datetime, timezone

import streamlit as st

from trustcheck.api import fetch_event_by_slug, fetch_order_book
from trustcheck.db import get_connection
from trustcheck.lookup import candidate_markets, choosable, parse_polymarket_url, token_for_side
from trustcheck.orderbook import parse_book
from trustcheck.report import (
    MAX_AMOUNT,
    TRADE_SIZES,
    break_even,
    build_report,
    cost_line,
    cost_per_share,
    format_dollars,
    similar_line,
)

st.set_page_config(page_title="Polychecker", page_icon="🔍", layout="centered")

BLUE = "#4c6fff"    # trade cost
AMBER = "#ffb020"   # fee

RATING_COLOURS = {"Smooth": "green", "Mixed": "orange", "Rough": "red"}

FLAG_TEXT = {
    "no_bids": "Nobody is bidding to buy this market right now, so there is no midpoint and the trade cost can't be measured.",
    "no_asks": "Nobody is selling shares on this side right now, so there is nothing to buy.",
    "wide_spread": "The gap between the best buy price and the best sell price is wide (more than 5 ticks), so the midpoint may not reflect a price you could actually get.",
    "thin_best_bid": "The best bid is under $100 of buying interest, so the midpoint may be misleading.",
}


def esc(text):
    # Streamlit treats $...$ as math, so a backslash makes each $ print as a plain dollar sign.
    return text.replace("$", "\\$")


def cents(price):
    """Price in cents. Under 1 cent we need two decimals, or 0.15 cents shows as 0.1 cents."""
    c = price * 100
    return f"{c:.2f}¢" if c < 1 else f"{c:.1f}¢"


def chance(p):
    """A probability as a percent. Small ones need two decimals, or 0.21% shows as 0.2%."""
    return f"{p:.2%}" if p < 0.01 else f"{p:.1%}"


def cost_bar(c, max_pct):
    """One horizontal bar: blue = trade cost, amber = fee, both scaled so the biggest bar fills the track.
    &#36; is the HTML code for a dollar sign (same math problem as esc, different fix)."""
    base = c["spent"] * max_pct
    trade_w = max(c["cost_dollars"], 0) / base * 100
    fee_w = c["fee"] / base * 100
    return (
        '<div style="display:flex;align-items:center;gap:10px;margin:8px 0">'
        f'<div style="width:70px;font-weight:600">{format_dollars(c["dollars"]).replace("$", "&#36;")}</div>'
        '<div style="flex:1;background:rgba(128,128,128,.18);border-radius:6px;height:18px;'
        'display:flex;overflow:hidden">'
        f'<div style="width:{trade_w:.1f}%;background:{BLUE}"></div>'
        f'<div style="width:{fee_w:.1f}%;background:{AMBER}"></div></div>'
        f'<div style="width:60px;text-align:right;font-weight:600">{c["total_pct"]:.1%}</div>'
        '</div>'
    )


def range_bar(lo, hi, rate):
    """A 0-100% track, a shaded stretch for the 95% range and a dark tick for the observed YES rate."""
    return (
        '<div style="position:relative;height:14px;background:rgba(128,128,128,.18);'
        'border-radius:8px;margin:14px 0 4px">'
        f'<div style="position:absolute;left:{lo * 100:.1f}%;width:{(hi - lo) * 100:.1f}%;height:14px;'
        f'background:{BLUE};opacity:.45;border-radius:8px"></div>'
        f'<div style="position:absolute;left:{rate * 100:.1f}%;top:-3px;width:4px;height:20px;'
        f'background:{BLUE};border-radius:2px"></div></div>'
        '<div style="display:flex;justify-content:space-between;font-size:12px;opacity:.6">'
        '<span>0%</span><span>100%</span></div>'
    )


@st.cache_data(ttl=60)
def load_options(event_slug, market_slug):
    """Cached for 60s: Streamlit re-runs this file on every click, and this stops each click from re-downloading the event."""
    event = fetch_event_by_slug(event_slug)
    return choosable(candidate_markets(event, market_slug))


# ---------- Header ----------
st.markdown(
    """
    <div style="text-align:center;padding:1.5rem 0 0.5rem">
      <div style="font-size:3.2rem;font-weight:800;letter-spacing:-1px;line-height:1.1">
        <span>🔍</span>
        <span style="background:linear-gradient(90deg,#4c6fff,#9b5cff);
                     -webkit-background-clip:text;-webkit-text-fill-color:transparent">PolyChecker</span>
      </div>
      <div style="font-size:1.1rem;opacity:.8;margin-top:.5rem">
        See what a Polymarket trade would <b>really cost</b>,<br>and how similar markets turned out.
      </div>
      <div style="font-size:.85rem;opacity:.55;margin-top:.6rem">
        Unofficial and not affiliated with Polymarket. Informational only, not advice.
      </div>
    </div>
    """,
    unsafe_allow_html=True,
)

url = st.text_input("Polymarket link", placeholder="https://polymarket.com/event/...",
                    label_visibility="collapsed")

if url:
    # 1. Link -> event -> markets.
    try:
        event_slug, market_slug = parse_polymarket_url(url)
        with st.spinner("Finding the market..."):
            options = load_options(event_slug, market_slug)
    except ValueError as e:
        st.error(f"Couldn't use that link: {e}")
        st.stop()

    if not options:
        st.warning("No tradable markets found in this event.")
        st.stop()

    # 2. One market: nothing to choose. Several: the dropdown (typing filters it).
    if len(options) == 1:
        market = options[0]
    else:
        market = st.selectbox(
            f"{len(options)} markets in this event. Pick one (type to search)",
            options,
            format_func=lambda m: m["question"],
        )

    # 3. Which side, and how much.
    left, right = st.columns(2)
    side = left.radio("Side", ["yes", "no"], format_func=str.upper, horizontal=True)
    amount = right.number_input("Amount ($)", min_value=1.0, max_value=float(MAX_AMOUNT),
                                value=100.0, step=50.0)

    # 4. Live order book for that side, then the report.
    try:
        with st.spinner("Reading the live order book..."):
            book = parse_book(fetch_order_book(token_for_side(market, side)))
    except Exception as e:   # network trouble or an unexpected response: show it, don't crash the page
        st.error(f"Couldn't load the order book: {e}")
        st.stop()

    # The user's amount comes first. The fixed sizes are for the comparison in More details.
    amounts = [amount] + [d for d in TRADE_SIZES if d != amount]
    conn = get_connection()
    try:
        report = build_report(market, book, conn, amounts=amounts, side=side)
    finally:
        conn.close()

    SIDE = side.upper()
    mine = report["costs"][0]
    record = report["similar_all"]

    # ---------- Main card ----------
    with st.container(border=True):
        title, corner = st.columns([3, 1])
        title.subheader(esc(report["question"] or "Untitled market"))
        rating = report["rating"]
        with corner:
            st.caption("Trading conditions")
            st.badge(rating["label"], color=RATING_COLOURS[rating["label"]])
        st.caption(esc(f"{rating['label']}: {', '.join(rating['reasons'])}. This rating covers how easy and cheap "
                       f"{SIDE} is to trade, not who will win. It is a rough guide and may be inaccurate."))

        for code in report["flags"]:
            st.warning(FLAG_TEXT.get(code, code), icon="⚠️")

        # 1. Real cost
        if mine["shares"] == 0:
            st.markdown("**Real cost:** nothing to buy right now.")
        elif mine["total_cost"] is None:
            st.markdown(esc(f"**Real cost:** can't be measured, because nobody is bidding. "
                            f"The fee alone is ${mine['fee']:.2f}."))
        else:
            st.markdown(esc(f"**Real cost:** about ${mine['total_cost']:.2f} of your "
                            f"{format_dollars(mine['spent'])} goes to trading costs ({mine['total_pct']:.1%})."))
        if mine["shares"] > 0 and mine["unfilled"] > 0:
            st.caption(esc(f"Only ${mine['spent']:.2f} of your {format_dollars(amount)} can be filled right now."))

        # 2. Break-even
        needed = break_even(mine)
        if needed is not None:
            if needed < 1:
                st.markdown(f"**Break-even:** {SIDE} needs about a {chance(needed)} chance to cover your costs.")
            else:
                st.markdown(f"**Break-even:** at this price, even a {SIDE} result would not cover your costs.")

        # 3. Similar markets
        if record is None:
            st.markdown("**Similar markets:** not available without a midpoint.")
        elif not record["enough"]:
            st.markdown(f"**Similar markets:** not enough to compare (only {record['n']}).")
        else:
            lo, hi = record["interval"]
            hits = record.get("hits", record["yes"])
            st.markdown(f"**Similar markets:** {hits} of {record['n']} in this price range resolved {SIDE} "
                        f"({record['rate']:.1%}, 95% range {lo:.1%} to {hi:.1%}).")

        # Reasons the record may not fit. They stay on the main card so nobody misses them.
        if record is not None and record["enough"]:
            if report["far_from_end"]:
                st.info(f"This record is based on prices {report['record_days']} days before the scheduled end. "
                        "This market ends much later, so the comparison may not fit.")
            volume, floor = report["volume"], report["sample_floor"]
            if volume is not None and floor is not None and volume < floor:
                st.info(esc(f"This market has less trading than any market in the record "
                            f"(about ${volume:,.0f} vs. at least ${floor:,.0f}), "
                            f"so the comparison may not fit it well."))

        # 4. End date
        if report["days_left"] is None:
            st.markdown("**Ends:** no date listed.")
        else:
            days = report["days_left"]
            when = "date has passed" if days < 0 else "in less than a day" if days < 1 else f"in about {days:,.0f} days"
            st.markdown(f"**Ends:** {report['end_date'][:10]} ({when})")

    # ---------- More details ----------
    with st.expander("More details"):
        st.markdown("#### Cost breakdown")
        if report["mid"] is not None:
            st.markdown(f"Midpoint {cents(report['mid'])}, spread {cents(report['spread'])}")
        if mine["shares"] > 0:
            st.markdown(esc(cost_line(mine)))
            st.markdown(f"You would receive about {mine['shares_net']:,.0f} {SIDE} shares after the fee.")
            per_share = cost_per_share(mine)
            if per_share is not None:
                st.markdown(f"That is about {cents(per_share)} per share above the midpoint.")

        measurable = sorted((c for c in report["costs"] if c["total_cost"] is not None),
                            key=lambda c: c["dollars"])
        if measurable:
            max_pct = max(c["total_pct"] for c in measurable)
            if max_pct > 0:
                st.markdown("**How the cost changes with the amount**")
                st.markdown(
                    "".join(cost_bar(c, max_pct) for c in measurable)
                    + f'<div style="font-size:13px;opacity:.75">'
                      f'<span style="color:{BLUE}">■</span> trade cost &nbsp; '
                      f'<span style="color:{AMBER}">■</span> fee &nbsp; '
                      f'(share of the amount spent)</div>',
                    unsafe_allow_html=True,
                )
                for c in measurable:
                    if c["unfilled"] > 0:
                        st.caption(esc(f"{format_dollars(c['dollars'])}: only ${c['spent']:.2f} can be filled."))

        st.markdown("#### Resolution rules")
        st.markdown(esc(report["rules"] or "No rules were listed for this market."))

        st.markdown("#### About the record")
        for label, key in (("All similar markets", "similar_all"), ("Excluding recurring", "similar_no_recurring")):
            r = report[key]
            if r is not None and r["enough"]:
                st.markdown(range_bar(*r["interval"], r["rate"]), unsafe_allow_html=True)
            st.caption(similar_line(label, r))
        st.caption(f"Resolved non-sports markets from 2023 to 2026, using the price {report['record_days']} days before the scheduled end. "
                   "Past markets do not predict this one.")

        st.markdown("#### What the terms mean")
        st.markdown(esc(
            "- **Midpoint**: halfway between the best price to buy and the best price to sell.\n"
            "- **Trade cost**: how much more than the midpoint you'd pay on average, because buying uses up the cheapest offers first.\n"
            "- **Fee**: Polymarket's taker fee for buying at the current price.\n"
            "- **Break-even**: a winning share pays $1, so this is what you spend per share you keep.\n"
            "- **95% range**: the shaded stretch on the bar. The tick is the observed rate."
        ))

    st.caption(f"Order book snapshot: {datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S} UTC. "
               "Prices change; reload to refresh.")
