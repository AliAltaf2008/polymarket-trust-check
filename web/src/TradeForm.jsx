import { useState } from "react";

const QUICK_PICKS = [100, 500, 1000];

export default function TradeForm({ event, market }) {
  const [amount, setAmount] = useState("100");
  const [side, setSide] = useState("yes");
  const [report, setReport] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e) {
    e.preventDefault();
    setError("");
    setReport(null);
    setLoading(true);

    try {
      const query = new URLSearchParams({ event, market: market.slug, amount, side });
      const response = await fetch(`/api/report?${query}`);
      const data = await response.json();

      if (response.ok) {
        setReport(data);
      } else if (response.status === 422) {
        setError("Enter an amount between $1 and $1,000,000");
      } else {
        setError(data.detail);
      }
    } catch {
      setError("Could not reach the PolyChecker Server");
    } finally {
      setLoading(false);
    }
  }

  return (
    <section>
      <h2>{market.question}</h2>

      <form onSubmit={handleSubmit}>
        <fieldset>
          <legend>Side</legend>
          {["yes", "no"].map((option) => (
            <label key={option}>
              <input
                type="radio"
                name="side"
                value={option}
                checked={side === option}
                onChange={(e) => setSide(e.target.value)}
              />
              {option.toUpperCase()}
            </label>
          ))}
        </fieldset>

        <label htmlFor="amount">Amount ($)</label>
        <input
          id="amount"
          type="number"
          min="1"
          max="1000000"
          step="any"
          value={amount}
          onChange={(e) => setAmount(e.target.value)}
          required
        />
        {QUICK_PICKS.map((pick) => (
          <button key={pick} type="button" onClick={() => setAmount(String(pick))}>
            ${pick.toLocaleString()}
          </button>
        ))}

        <button disabled={loading}>{loading ? "Checking..." : "Check cost"}</button>
      </form>

      {error && <p role="alert">{error}</p>}
      {report && <pre>{JSON.stringify(report, null, 2)}</pre>}
    </section>
  );
}
