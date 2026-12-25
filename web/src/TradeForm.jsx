import { useEffect, useState } from "react";
import Avatar from "./Avatar.jsx";
import Report from "./Report.jsx";
import { price } from "./format.js";

const QUICK_PICKS = [100, 500, 1000];
const MAX_AMOUNT = 1000000;

export default function TradeForm({ event, market, onChangeMarket }) {
  const [amount, setAmount] = useState("100");
  const [side, setSide] = useState("yes");
  const [report, setReport] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const dollars = Number(amount.replace(/[$,\s]/g, ""));
  const validAmount = dollars >= 1 && dollars <= MAX_AMOUNT;

  const prices = {
    yes: market.yes_price,
    no: market.yes_price === null ? null : 1 - market.yes_price,
  };

  useEffect(() => {
    if (!validAmount) {
      return;
    }

    const controller = new AbortController();

    async function loadReport() {
      setError("");
      try {
        const query = new URLSearchParams({ event, market: market.slug, amount: dollars, side });
        const response = await fetch(`/api/report?${query}`, { signal: controller.signal });
        const data = await response.json();

        if (response.ok) {
          setReport(data);
        } else {
          setReport(null);
          setError(typeof data.detail === "string" ? data.detail : "Something you entered isn't valid");
        }
      } catch {
        if (controller.signal.aborted) {
          return;
        }
        setReport(null);
        setError("PolyChecker isn't responding right now. Try again in a minute");
      }
      if (!controller.signal.aborted) {
        setLoading(false);
      }
    }

    setLoading(true);
    const timer = setTimeout(loadReport, 300);

    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [event, market.slug, dollars, validAmount, side]);

  return (
    <>
      <div className="trade slide-in">
        <div className="trade-title">
          <Avatar name={market.name} image={market.image} large />
          <div>
            <h2>{market.question}</h2>
            {onChangeMarket && (
              <button type="button" className="text-button" onClick={onChangeMarket}>
                Change market
              </button>
            )}
          </div>
        </div>

        <div className="sides" role="group" aria-label="Side">
          {["yes", "no"].map((option) => (
            <button
              key={option}
              type="button"
              className={`side side-${option}`}
              aria-pressed={side === option}
              onClick={() => setSide(option)}
            >
              {option.toUpperCase()} {prices[option] !== null && price(prices[option])}
            </button>
          ))}
        </div>

        <div className="amount-row">
          <label htmlFor="amount">Amount</label>
          {QUICK_PICKS.map((pick) => (
            <button key={pick} type="button" className="chip" onClick={() => setAmount(String(pick))}>
              ${pick.toLocaleString("en-US")}
            </button>
          ))}
          <div className="amount-box">
            <span aria-hidden="true">$</span>
            <input
              id="amount"
              inputMode="decimal"
              autoComplete="off"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
          </div>
        </div>

        {!validAmount && (
          <p className="error" role="alert">Enter an amount from $1 to $1,000,000</p>
        )}
        {validAmount && error && <p className="error" role="alert">{error}</p>}
        {validAmount && loading && !report && (
          <p className="muted" role="status">Getting live prices</p>
        )}
      </div>

      {report && <Report report={report} updating={loading || !validAmount} />}
    </>
  );
}
