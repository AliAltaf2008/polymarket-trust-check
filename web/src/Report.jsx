import { useEffect, useRef, useState } from "react";
import { cents, chance, money, percent, wholeMoney } from "./format.js";
import { scrollTo } from "./scroll.js";

const FLAG_TEXT = {
  no_bids: "Nobody is bidding on this side right now, so there is no midpoint and the trade cost can't be measured.",
  no_asks: "Nobody is selling shares on this side right now, so there is nothing to buy.",
  wide_spread: "The gap between the best buy price and the best sell price is wide, so the midpoint may not be a price you could actually get.",
  thin_best_bid: "The best bid is under $100 of buying interest, so the midpoint may be misleading.",
};

function countHits(record) {
  return record.hits ?? record.yes;
}

function recordHeadline(record, side) {
  if (record === null) {
    return "Similar markets can't be compared without a midpoint";
  }
  if (!record.enough) {
    return `Not enough similar markets to compare (only ${record.n})`;
  }
  const hits = countHits(record);
  if (hits === 0) {
    return `None of ${record.n} similar markets resolved ${side}`;
  }
  if (hits === record.n) {
    return `All ${record.n} similar markets resolved ${side}`;
  }
  const inTen = Math.round(record.rate * 10);
  if (inTen === 0) {
    return `Fewer than 1 in 10 similar markets resolved ${side}`;
  }
  if (inTen === 10) {
    return `More than 9 in 10 similar markets resolved ${side}`;
  }
  return `About ${inTen} in 10 similar markets resolved ${side}`;
}

function receiptLines(cost) {
  const toCents = (dollars) => Math.round(dollars * 100);
  const total = toCents(cost.total_cost);
  const fee = Math.min(toCents(cost.fee), total);
  return {
    shares: (toCents(cost.spent) - total) / 100,
    aboveMidpoint: (total - fee) / 100,
    fee: fee / 100,
    total: total / 100,
  };
}

function endDate(report) {
  if (report.end_date === null) {
    return "No date listed";
  }
  const date = new Date(report.end_date).toLocaleDateString("en-US", { dateStyle: "long" });
  return report.days_left < 0 ? `${date} (passed)` : date;
}

function Line({ label, children, strong = false }) {
  return (
    <div className={strong ? "line line-strong" : "line"}>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

export default function Report({ report, updating }) {
  const [open, setOpen] = useState(false);
  const details = useRef(null);

  useEffect(() => {
    if (open) {
      scrollTo(details.current);
    }
  }, [open]);

  const cost = report.costs[0];
  const side = report.side.toUpperCase();
  const record = report.similar_all;
  const hasRecord = record !== null && record.enough;
  const measurable = cost.total_cost !== null;
  const canBuy = cost.shares > 0;
  const lines = measurable ? receiptLines(cost) : { fee: cost.fee };
  const lessTrading =
    report.volume !== null && report.sample_floor !== null && report.volume < report.sample_floor;

  return (
    <div className={updating ? "report updating" : "report"} aria-busy={updating}>
      <article className="receipt">
        <div className="paper">
          <div className="receipt-top">
            <h3>{canBuy ? `Where your ${wholeMoney(cost.spent)} goes` : "Nothing to buy right now"}</h3>
            <span className="rating">Trading conditions: {report.rating.label}</span>
          </div>

          {canBuy && (
            <>
              <dl>
                {measurable && (
                  <>
                    <Line label={`Goes into your ${side} shares`}>
                      {money(lines.shares)}
                    </Line>
                    <Line label="Paying above the midpoint">{money(lines.aboveMidpoint)}</Line>
                  </>
                )}
                <Line label="Polymarket's fee">{money(lines.fee)}</Line>
              </dl>
              <hr />
              <div className="total">
                <span>Trading costs</span>
                {measurable ? <strong>{money(lines.total)}</strong> : <span>Can't be measured</span>}
              </div>
            </>
          )}
          <hr />

          <dl>
            {canBuy && (
              <Line label={`To cover your costs, ${side} needs`} strong>
                {cost.break_even < 1 ? `about ${chance(cost.break_even)}` : "more than 100%"}
              </Line>
            )}
            <Line label="Market ends" strong>{endDate(report)}</Line>
          </dl>
          <hr />

          <h4>{recordHeadline(record, side)}</h4>
          {hasRecord && (
            <>
              <div className="dots" aria-hidden="true">
                {Array.from({ length: 10 }, (_, i) => (
                  <span key={i} className={i < Math.round(record.rate * 10) ? "dot dot-on" : "dot"} />
                ))}
              </div>
              <p>
                {countHits(record)} of {record.n}. The record uses prices from 7 days before close.
                {report.far_from_end && " This market ends much later, so the comparison may not fit."}
                {lessTrading &&
                  " This market has less trading than any market in the record, so the comparison may not fit it well."}
              </p>
            </>
          )}

          {cost.unfilled > 0 && canBuy && (
            <p className="warning">
              Only {money(cost.spent)} of your {wholeMoney(cost.dollars)} can be filled right now.
            </p>
          )}
          {report.flags.map((flag) => (
            <p key={flag} className="warning">{FLAG_TEXT[flag] ?? flag}</p>
          ))}

          <button
            type="button"
            className="primary details-button"
            aria-expanded={open}
            onClick={() => setOpen(!open)}
          >
            {open ? "Hide details" : "More details"}
          </button>
        </div>
        <div className="torn-edge" aria-hidden="true" />
      </article>

      {open && (
        <div className="details" ref={details}>
          <div className="details-card slide-in">
            <section>
              <h3>Prices behind the receipt</h3>
              <dl>
                {report.mid !== null && (
                  <>
                    <Line label="Midpoint" strong>{cents(report.mid)}</Line>
                    <Line label="Spread" strong>{cents(report.spread)}</Line>
                  </>
                )}
                {canBuy ? (
                  <>
                    <Line label="Average price before the fee" strong>{cents(cost.avg_price)}</Line>
                    <Line label="Average price including the fee" strong>{cents(cost.break_even)}</Line>
                    <Line label="Shares you would receive" strong>
                      {cost.shares_net.toLocaleString("en-US", { maximumFractionDigits: 2 })}
                    </Line>
                  </>
                ) : (
                  <p>There are no shares for sale, so there are no prices to show.</p>
                )}
              </dl>
            </section>

            {hasRecord && (
              <section>
                <h3>How sure is the record?</h3>
                <p>
                  {percent(record.rate)} of similar markets resolved {side}. The 95% range is{" "}
                  {percent(record.interval[0])} to {percent(record.interval[1])}.
                </p>
                <div className="scale" aria-hidden="true">
                  <div
                    className="scale-range"
                    style={{
                      left: percent(record.interval[0]),
                      width: percent(record.interval[1] - record.interval[0]),
                    }}
                  />
                  <div className="scale-mark" style={{ left: percent(record.rate) }} />
                </div>
                <div className="scale-ends" aria-hidden="true">
                  <span>0%</span>
                  <span>100%</span>
                </div>
                <p>
                  {report.similar_no_recurring?.enough &&
                    `Without recurring markets it is ${countHits(report.similar_no_recurring)} of ${report.similar_no_recurring.n}, or ${percent(report.similar_no_recurring.rate)}. `}
                  The record covers resolved non-sports markets from 2023 to 2026. Past markets do not
                  predict this one.
                </p>
              </section>
            )}

            <section>
              <h3>Resolution rules</h3>
              <p className="rules">{report.rules || "No rules were listed."}</p>
            </section>

            <section>
              <h3>Why are trading conditions "{report.rating.label}"?</h3>
              <p>
                Because {report.rating.reasons.join(", and ")}. This rates how easy and cheap {side} is
                to trade, not who will win. It is a rough guide and may be inaccurate.
              </p>
            </section>
          </div>
        </div>
      )}
    </div>
  );
}
