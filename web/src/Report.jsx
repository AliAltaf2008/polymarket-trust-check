import { useEffect, useRef, useState } from "react";
import { cents, chance, money, percent, wholeMoney } from "./format.js";
import { scrollTo } from "./scroll.js";

const DIFFICULTY = { Smooth: "Easy", Mixed: "Medium", Rough: "Hard" };

const FLAG_TEXT = {
  no_bids: "Nobody is offering to buy this side right now so there is no market price and the cost can't be measured",
  no_asks: "Nobody is selling shares on this side right now so there is nothing to buy",
  wide_spread: "Buyers and sellers are far apart on price so the market price may not be one you could actually get",
  thin_best_bid: "The best offer to buy is for less than $100 so the market price may be misleading",
};

function countHits(record) {
  return record.hits ?? record.yes;
}

function recordHeadline(record, side) {
  if (record === null) {
    return "Past markets can't be compared without a market price";
  }
  if (!record.enough) {
    return `Not enough past markets at a similar price to compare (only ${record.n})`;
  }
  const hits = countHits(record);
  if (hits === 0) {
    return `None of ${record.n} past markets at a similar price ended in ${side}`;
  }
  if (hits === record.n) {
    return `All ${record.n} past markets at a similar price ended in ${side}`;
  }
  const inTen = Math.round(record.rate * 10);
  if (inTen === 0) {
    return `Fewer than 1 in 10 past markets at a similar price ended in ${side}`;
  }
  if (inTen === 10) {
    return `More than 9 in 10 past markets at a similar price ended in ${side}`;
  }
  return `About ${inTen} in 10 past markets at a similar price ended in ${side}`;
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
  const [closing, setClosing] = useState(false);
  const details = useRef(null);
  const folding = useRef(null);

  useEffect(() => {
    if (open) {
      scrollTo(details.current);
    }
  }, [open]);

  function toggleDetails() {
    if (!open) {
      setOpen(true);
      return;
    }

    if (closing) {
      folding.current.cancel();
      setClosing(false);
      return;
    }

    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      setOpen(false);
      return;
    }

    const card = details.current;
    const gap = getComputedStyle(card.parentElement).rowGap;
    setClosing(true);
    folding.current = card.animate(
      [
        { height: `${card.offsetHeight}px`, marginTop: "0px", opacity: 1 },
        { height: "0px", marginTop: `-${gap}`, opacity: 0 },
      ],
      { duration: 400, easing: "cubic-bezier(0.4, 0, 0.2, 1)", fill: "forwards" }
    );
    folding.current.onfinish = () => {
      setOpen(false);
      setClosing(false);
    };
  }

  const cost = report.costs[0];
  const difficulty = DIFFICULTY[report.rating.label] ?? report.rating.label;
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
            <span className="rating">Trading difficulty: {difficulty}</span>
          </div>

          {canBuy && (
            <>
              <dl>
                {measurable && (
                  <>
                    <Line label={`What your ${side} shares are worth`}>
                      {money(lines.shares)}
                    </Line>
                    <Line label="Extra charged by sellers">{money(lines.aboveMidpoint)}</Line>
                    <p className="hint">
                      Sellers charge {cents(cost.avg_price)} per share and the market price is{" "}
                      {cents(report.mid)}
                    </p>
                  </>
                )}
                <Line label="Polymarket's fee">{money(lines.fee)}</Line>
              </dl>
              <hr />
              <div className="total">
                <span>Cost of making this trade</span>
                {measurable ? <strong>{money(lines.total)}</strong> : <span>Can't be measured</span>}
              </div>
              {measurable && (
                <p className="hint">The extra charged by sellers plus Polymarket's fee</p>
              )}
            </>
          )}
          <hr />

          <dl>
            {canBuy && (
              <>
                <Line label={`How likely ${side} must be for you to break even`} strong>
                  {cost.break_even < 1 ? chance(cost.break_even) : "More than 100%"}
                </Line>
                <p className="hint">
                  You pay {cents(cost.break_even)} per share including the fee. Each share pays $1 if{" "}
                  {side} wins and $0 if it loses
                </p>
              </>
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
                {countHits(record)} of {record.n} past markets. Their prices are from {report.record_days} days
                before they were due to end
                {report.far_from_end && ". This market ends much later so the comparison may not fit"}
                {lessTrading &&
                  ". This market has less trading than any of those markets so the comparison may not fit it well"}
              </p>
            </>
          )}

          {cost.unfilled > 0 && canBuy && (
            <p className="warning">
              Only {money(cost.spent)} of your {wholeMoney(cost.dollars)} can be spent right now because not enough shares are for sale
            </p>
          )}
          {report.flags.map((flag) => (
            <p key={flag} className="warning">{FLAG_TEXT[flag] ?? flag}</p>
          ))}

          <button
            type="button"
            className="primary details-button"
            aria-expanded={open && !closing}
            onClick={toggleDetails}
          >
            {open && !closing ? "Hide details" : "More details"}
          </button>
        </div>
        <div className="torn-edge" aria-hidden="true" />
      </article>

      {open && (
        <div className={closing ? "details closing" : "details"} ref={details}>
          <div className="details-card slide-in">
            <section>
              <h3>The prices behind this receipt</h3>
              <dl>
                {report.mid !== null && (
                  <>
                    <Line label="Market price (halfway between buyers and sellers)" strong>
                      {cents(report.mid)}
                    </Line>
                    <Line label="Price gap between buyers and sellers" strong>{cents(report.spread)}</Line>
                  </>
                )}
                {canBuy ? (
                  <>
                    <Line label="What you pay per share before the fee" strong>{cents(cost.avg_price)}</Line>
                    <Line label="What you pay per share with the fee" strong>{cents(cost.break_even)}</Line>
                    <Line label="Shares you get" strong>
                      {cost.shares_net.toLocaleString("en-US", { maximumFractionDigits: 2 })}
                    </Line>
                  </>
                ) : (
                  <p>There are no shares for sale so there are no prices to show</p>
                )}
              </dl>
            </section>

            {hasRecord && (
              <section>
                <h3>How reliable is the comparison?</h3>
                <p>
                  {percent(record.rate)} of past markets at a similar price ended in {side}. Because this is
                  only {record.n} markets the true rate could be anywhere from about{" "}
                  {percent(record.interval[0])} to {percent(record.interval[1])}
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
                    `Leaving out markets that repeat every week or month it is ${countHits(report.similar_no_recurring)} of ${report.similar_no_recurring.n} or ${percent(report.similar_no_recurring.rate)}. `}
                  These are finished non-sports markets from 2023 to 2026. They do not predict this one
                </p>
              </section>
            )}

            <section>
              <h3>How this market is decided</h3>
              <p className="rules">{report.rules || "No rules were listed"}</p>
            </section>

            <section>
              <h3>Why is the trading difficulty "{difficulty}"?</h3>
              <p>
                Because {report.rating.reasons.join(" and ")}. This rates how easy and cheap {side} is
                to trade and not who will win. It is a rough guide and may be inaccurate
              </p>
            </section>
          </div>
        </div>
      )}
    </div>
  );
}
