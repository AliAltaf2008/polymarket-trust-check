# PolyChecker

> **Unofficial.** Not affiliated with, endorsed by, or connected to Polymarket.
> **Informational only, not financial advice.**
> **Read-only:** no wallet, no login, no trading. It only reads public market data.

**Status:** private pre-release, not yet public.

## What it is

Paste a Polymarket link, pick a market (if the event has several), and PolyChecker shows:

- **The cost to buy YES or NO right now** for the amount you enter. It walks the live order book from the
  cheapest offer upward, the way a real buy order would fill, and splits the cost into a
  *trade cost* (paying more than the midpoint) and Polymarket's *taker fee*.
- **Warnings** about the order book: a wide spread, a thin best bid, or a side with no orders.
- **A similar-market record:** among past resolved markets that were priced like this one about a
  week, a month or three months before they were due to end (whichever fits the time this market has
  left), how often YES actually happened, with a 95% range.

## Setup and run

Requires Python 3.12.

```zsh
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 1. Build the database

The similar-market record reads from a local SQLite file, `data/trustcheck.db`. It is not in the
repo, so build it first with `run_ingest.py`:

```zsh
python run_ingest.py [min] [max|none] [target] [page_size] [date_min|default] [date_max|default]

# example: ask for volume $5,000 to $500,000, stop after 100 kept markets, 50 per page, markets ending in 2024
python run_ingest.py 5000 500000 100 50 2024-01-01 2025-01-01
```

| Argument | Meaning | Default |
|---|---|---|
| `min` | minimum market volume in dollars. Results arrive from highest volume to lowest, so a small `target` stops well above the minimum | 5000 |
| `max` | maximum volume, or `none` for no limit | none |
| `target` | stop once this many markets are kept. Results arrive from highest volume to lowest, so a small target stops well above `min` | 20 |
| `page_size` | markets per API page (the API allows at most 100) | 20 |
| `date_min` / `date_max` | window for the market's end date, as `YYYY-MM-DD`, or `default` | 2025-01-01 to 2026-11-01 |

It stops at the target, when the API runs out of pages, or after 30 pages. It saves after every
page, so re-running adds to the database instead of starting over. At the end it prints how many
markets were dropped and why.

The larger markets in the current database came from running `run_ingest.py` several times, by volume band and
end-date window. These are the runs used to build it, not necessarily the only way to build one.
Re-running adds to the database, so repeated lines are expected.

Default window (market end dates 2025-01-01 to 2026-11-01):

```zsh
python run_ingest.py 50000 500000 30
python run_ingest.py 50000 500000 20 20
python run_ingest.py 50000 500000 80 50
python run_ingest.py 50000 500000 200 50
python run_ingest.py 5000 50000 60 50
python run_ingest.py 5000 50000 150 100
python run_ingest.py 500000 none 40 50
```

2024 only:

```zsh
python run_ingest.py 5000 500000 100 50 2024-01-01 2025-01-01
python run_ingest.py 5000 50000 100 50 2024-01-01 2025-01-01
python run_ingest.py 50000 500000 150 50 2024-01-01 2025-01-01
python run_ingest.py 500000 none 80 50 2024-01-01 2025-01-01
python run_ingest.py 50000 500000 400 50 2024-01-01 2025-01-01
```

2023 only:

```zsh
python run_ingest.py 50000 500000 400 50 2023-01-01 2024-01-01
```

#### What the current database holds

37,172 resolved markets have at least one usable price. End dates run from January 2023 to November
2026, and about 92% are from 2025 and 2026 (66% from 2026 alone).

| Price taken before the scheduled end | Markets | Events | Recurring | Disputed (kept) |
|---|---|---|---|---|
| 7 days | 35,173 | 11,974 | 10,047 | 388 |
| 30 days | 18,800 | 6,876 | 2,834 | 239 |
| 90 days | 6,475 | 2,731 | 142 | 101 |

By volume, the 7-day record has 20,251 markets at $5,000–$42,600, 11,917 at $42,600–$500,000 and 3,005
above $500,000. Polymarket counts volume in shares, not dollars spent: 1,000 shares bought at 5¢ add
1,000 to the volume. The file also holds 2,038 resolved markets with no usable price and 100
unresolved ones. The record ignores both.

Most of these markets were added from 2026-12-24 to 26, in two downloads that work through narrow
volume slices for each year and limit how many markets one event can add to a slice (about 3). An event
can still appear in several slices: the largest one has 28 markets in the 7-day record.

- `python -m small_market_test.collect`: 2,830 markets ($1,000 to $5,000,000 of volume; only those
  over $5,000 were added)
- `python -m small_market_test.overnight`: 34,965 markets ($5,000 to $5,000,000) over several runs, until
  every slice was finished

The 30 and 90 day prices, and the corrected 7-day ones (see "Why the scheduled end" below), came from
`small_market_test/horizon_collect.py` and `small_market_test/build_horizons.py`.
`run_ingest.py` only saves the 7-day price.

To add a finished `overnight` download, run these in order. Each step reads the copy the one before it
made, and the app's own database isn't changed until you replace it with the last file:

```zsh
python -m small_market_test.add_overnight
python -m small_market_test.horizon_collect data/trustcheck.new.db
python -c "from small_market_test.build_horizons import build; print(build('data/trustcheck.final.db', 'data/trustcheck.new.db'))"
```

64 older markets with unreliable 50¢ prices were removed (see "Placeholder prices" below), using
`small_market_test/check_placeholders.py` and `small_market_test/build_record.py`.

### 2. Run the app

```zsh
streamlit run app.py
```

### 3. Run the tests

```zsh
python -m pytest
```

The tests don't need the database or the internet.

### Helper scripts

- **`check_buckets.py`**: prints the similar-market table for one price in each bucket, both "all"
  and "excluding recurring": the bucket range, the number of markets, YES count, rate, 95% range and
  whether there are enough markets. Use it to check the database after an ingest.
- **`compare.py <polymarket link>`**: prints the raw numbers for one market (fee schedule, best bid
  and ask, spread, and the shares, average price and fee for $100 and $500) so they can be checked
  against what the Polymarket site shows.

## Methodology

### Cost to buy

Buying NO uses NO's own order book, with the same maths.

- **Midpoint** is the reference price: halfway between the best bid and the best ask.
  Spread = best ask − best bid.
- **Walking the book:** asks are filled from the lowest price up until the dollar amount is used up.
  If the book runs out first, the card shows how much was actually fillable.
- **Trade cost** = (average fill price − midpoint) × shares bought.
- **Taker fee**, worked out for each price level that was filled and then added up:

  ```
  fee = shares × rate × (price × (1 − price)) ^ exponent
  ```

  `rate` and `exponent` come from the market's own `feeSchedule`. A market with `feesEnabled`
  false has no fee.
- **On buys, the fee is taken out of the shares you receive**, not added to the price. This was
  checked against the live site on one market (see [Validation](#validation)): $100 at 0.2¢ shows
  47,505 shares, not 50,000. Shares after the fee = shares − fee ÷ average price.
- **Total cost** = trade cost + fee.
- **Percentages** are of the amount actually spent, which can be less than the amount asked for
  when the book is thin.
- **Cost per share** on the card = total cost ÷ shares kept after the fee.
- With no bids there is no midpoint, so the trade cost can't be measured. The card shows the average
  price and the fee instead.

### Break-even chance

Amount spent ÷ shares kept after the fee. A winning share pays $1, so this is how likely the
outcome must be for the buy to cover its costs.

### Trading conditions rating

A rough guide to how easy and cheap one side is to trade. It does not rate the outcome. It always
uses a $100 buy, so it doesn't change with the amount entered. The cutoffs are our own choice.

| Rating | Total cost of a $100 buy |
|---|---|
| Smooth | up to 3% |
| Mixed | over 3%, up to 10% |
| Rough | over 10%, or $100 can't be filled, or one side of the book is empty |

A best bid under $100 lowers the rating by one step.

### Warnings

| Warning | When it shows |
|---|---|
| Wide spread | the spread is more than 5 ticks (ticks are the market's own tick size) |
| Thin best bid | the best bid is under $100 (price × size) |
| No bids | the bid side of the book is empty |
| No asks | the ask side is empty, so there is nothing to buy |

### Similar-market record

- **Which markets:** resolved Yes/No markets whose end dates run from 2023 to 2026, sports excluded
  (by tag, e.g. NBA, NFL, soccer, UFC). A market counts as resolved only if its final prices are
  ≥ 0.99 / ≤ 0.01, so unclear results are left out. Markets marked as disputed are recorded but are
  not currently excluded.
- **Which price:** the YES price 7, 30 and 90 days before the market's **scheduled** end. A market
  counts at a date only if it was still open then. The nearest point in the price history is used, and
  only if it is within 6 hours of that moment. Prices come from Polymarket's Data API, which only
  keeps a point every 3 to 12 hours for older markets.
- **Which of the three records:** the one closest to the time left. Up to 14 days left uses the 7-day
  record, 15 to 52 days the 30-day one, and longer the 90-day one. The cutoffs sit midway as ratios:
  √(7 × 30) ≈ 14 and √(30 × 90) ≈ 52.
- **Placeholder prices:** a new market can show about 50¢ before anyone has really traded. A market is
  dropped if its reference price is 49–51¢ and every earlier price in the previous day is too, or
  there are no earlier prices (`is_placeholder` in `trustcheck/ingest.py`).
- **NO side:** a NO price is looked up as its YES equivalent (NO at 97¢ is YES at 3¢), and the result
  is flipped (159 of 7,360 YES becomes 7,201 of 7,360 NO).
- **Markets that end much later:** the card shows a note when the end date is more than 180 days
  away, because even the 90-day record is a weak match.
- **Price buckets:** the current midpoint is placed in one of these ranges (`BUCKET_EDGES` in
  `trustcheck/stats.py`). A price exactly on an edge goes to the upper bucket:

  `0–1% · 1–5% · 5–10% · 10–20% · 20–30% · 30–50% · 50–60% · 60–70% · 70–100%`
- **95% range:** a Wilson score interval. It stays sensible at 0 or 100% YES, where a simple
  ± formula would claim certainty.
- **Not enough data:** a bucket with fewer than 30 markets (`MIN_SAMPLE`) shows "not enough similar
  markets" instead of a rate.
- **Excluding recurring:** a second line leaves out repeating series, i.e. markets tagged
  `Recurring`, `Tweet Markets`, `Weekly` or `Monthly` (capitalization ignored). Many near-identical
  copies of one series could otherwise dominate a bucket.
- **Why the buckets are narrow at low prices:** in the current data, outcomes change quickly near 0.
  Markets priced under 1% had 27 YES out of 8,209 (0.3%), while 1–5% had 159 YES out of 7,360 (2.2%). One wide
  0–5% bucket would blend them and overstate the chance for a 0.2¢ market. There are enough markets
  at low prices to split them and still keep every bucket above 30.
- **Why 50–70% is split in two:** 50–60% had 580 YES out of 1,086 (53.4%) and 60–70% had 616 out of
  1,014 (60.7%). One bucket would hide the difference.

### Why the scheduled end, and not the actual close

Until 2026-12-25 the record used the price 7 days before the market's *actual* close. That was a
look-ahead bias. "Will X happen by June 30?" closes early only if X happens, so the result helped choose
the price: YES markets were caught a week before the event, and NO markets a week before the deadline,
after their price had faded. YES looked more likely than it was.

Counting back from the scheduled end uses only what was known at the time. The 3,975 markets that had
already closed a week before their scheduled end have no 7-day price, and 2,362 others got a new one.
This table compares the two rules on the record as it was then, before the last 14,884 markets were added.

| Price | YES rate, old rule | YES rate, scheduled end |
|---|---|---|
| 0–1% | 0.4% | 0.4% |
| 1–5% | 2.4% | 2.3% |
| 5–10% | 8.3% | 7.1% |
| 10–20% | 18.3% | 14.4% |
| 20–30% | 28.5% | 23.3% |
| 30–50% | 40.5% | 34.9% |
| 50–60% | 56.5% | 49.0% |
| 60–70% | 66.4% | 61.7% |
| 70–100% | 89.7% | 88.7% |

### Are prices more accurate closer to the end?

Yes. For the 5,471 markets with a price at all three dates, the Brier score (the average squared
distance between the price and the result, lower is better) falls from 0.073 at 90 days to 0.049 at 30
days and 0.038 at 7 days.

### Do related markets make the 95% range too narrow?

The Wilson range assumes every market is independent, but some belong to the same event: the 35,173
markets in the 7-day record come from 11,974 events. To check whether that matters, `event_interval` in
`trustcheck/frames.py` redraws whole events at random 10,000 times (a bootstrap) and takes the
middle 95% of the YES rates.

| Bucket | Markets | Events | Wilson range | Event range |
|---|---|---|---|---|
| 0–1% | 8,209 | 3,355 | 0.2–0.5% | 0.2–0.5% |
| 1–5% | 7,360 | 4,534 | 1.9–2.5% | 1.8–2.6% |
| 5–10% | 3,043 | 2,251 | 6.6–8.5% | 6.6–8.5% |
| 10–20% | 3,896 | 2,597 | 14.7–17.0% | 14.8–16.9% |
| 20–30% | 2,741 | 2,086 | 21.8–25.0% | 21.8–24.9% |
| 30–50% | 3,245 | 2,335 | 34.2–37.5% | 34.2–37.5% |
| 50–60% | 1,086 | 867 | 50.4–56.4% | 50.1–56.8% |
| 60–70% | 1,014 | 880 | 57.7–63.7% | 57.5–63.9% |
| 70–100% | 4,579 | 3,644 | 88.6–90.3% | 88.5–90.4% |

In every bucket the two ranges nearly agree, so related markets make little difference and the card
uses Wilson. `python check_buckets.py` prints this comparison, and `python check_buckets.py 30` or `90`
prints it for the other two records.

### Do small markets behave like bigger ones?

This test was run before the scheduled-end fix above, so its prices follow the old rule.

`small_market_test/` compares 2,061 markets with $1,000–$42,600 of volume against 1,078 with
$42,600–$500,000. The measure is the YES rate minus the average price, small minus bigger. The first
row is the test whose rule was fixed before collecting the data. The others were added after seeing
it, so they are weaker evidence.

| Small markets | Difference (points) | Range |
|---|---|---|
| All (the fixed test, 97.5% range) | −3.7 | −6.2 to −1.3 |
| Without 49–51¢ prices (97.5% range) | −1.4 | −3.9 to +1.1 |
| $5,000–$42,600, without them (95% range) | −0.6 | −2.9 to +1.6 |
| $1,000–$5,000, without them (95% range) | −4.3 | −7.6 to −0.9 |

So the fixed test found a difference, and most of it appears to come from placeholder 50¢ prices.
That is why the record filters those out and includes markets from $5,000 up, but not below. Volume
here is the final total, not the volume at the time of the price, which could affect the comparison.

### Do big markets resolve YES more often than priced?

This test was run on 3,280 big markets before the last 14,884 markets were added. They seemed to: with
the old price rule, YES won 3.5 points more often than priced in markets that
ended over $500,000. Two biases explain it.

- **Selection:** final volume includes trading after the price was taken, and a surprise YES attracts
  it. For markets priced under 30¢, 91% of the volume (median) came after the price when YES won, against
  30% when NO won. Grouping by volume *at the time of the price* cut the gap to 1.2 points.
- **Look-ahead:** the price rule above. With the corrected prices the gap is −0.9 points (95% range
  −1.7 to 0.0).

So there is no sign that YES is underpriced in big markets. Markets that ended over $5,000,000 are not
in this test. The scripts are `small_market_test/volume_collect.py` and `volume_analyze.py`.

## Limitations

1. **Buys only.** It doesn't cost selling.
2. **One snapshot.** The order book is read once, when the page loads. Prices move, so reload to
   refresh.
3. **Volume-based taker rebates are ignored.** The fee shown is the full taker fee.
4. **Past markets do not predict this one.** The record shows how *other* markets at a similar price
   turned out, not the odds for this market.
5. **Fee rules can change.** The formula follows the fee schedule Polymarket publishes for each
   market today.
6. **Very small markets are not in the sample.** The smallest market in the record had about $5,000 of
   volume, and the card shows a notice for markets below that. Many small markets are also dropped
   because they have no usable price a week before they close (about 85% of those from $5,000 to $10,000).
7. **Some fast markets are missing.** Markets saved before the scheduled-end fix needed a price a week
   before their actual close, so ones that closed within days of opening were dropped. That could make
   YES look slightly less likely than it is.
8. **Recent markets dominate.** About 68% of the 7-day record is from 2026, so it mostly describes how
   Polymarket behaves now. The 90-day record is the smallest, and its ranges are up to ±7 points.
9. **Scheduled ends can be edited.** The record uses the end date Polymarket lists today. Where a
   question names a deadline, 91% are within a day of it.
10. **Validated on one market so far.** The live-site comparison covers one market on one day.
   Other fee rates and price levels follow the same formula but haven't been checked by hand.

## Validation

Polymarket's site compared with PolyChecker on one market, buying $100 of YES:
**"Will Phil Murphy win the 2028 Democratic presidential nomination?"**
([event page](https://polymarket.com/event/democratic-presidential-nominee-2028); choose Phil Murphy
in the list). Compared on 2026-11-26: the PolyChecker snapshot was taken at 21:09 UTC and the site
was read a few minutes later.

| | Polymarket site | PolyChecker |
|---|---|---|
| Best bid / ask | 0.1¢ / 0.2¢ | 0.1¢ / 0.2¢ |
| Spread | 0.1¢ | 0.1¢ |
| Average price | 0.2¢ | 0.2¢ |
| Shares received | 47,505 | 47,505 |

This case is also a test: `test_trade_cost_fee_is_taken_in_shares` in `tests/test_orderbook.py`.

TODO: add a screenshot and the demo video link.
