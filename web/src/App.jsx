import { useEffect, useRef, useState } from "react";
import Logo from "./Logo.jsx";
import MarketList from "./MarketList.jsx";
import TradeForm from "./TradeForm.jsx";
import { scrollTo } from "./scroll.js";

const EXAMPLE = "https://polymarket.com/event/democratic-presidential-nominee-2028";
const DISCLAIMER = "Unofficial and not affiliated with Polymarket. Informational only and not advice";

export default function App() {
  const [link, setLink] = useState("");
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState(null);
  const [loading, setLoading] = useState(false);

  const linkBox = useRef(null);
  const results = useRef(null);

  useEffect(() => {
    if (result) {
      scrollTo(results.current);
      results.current.focus({ preventScroll: true });
    }
  }, [result, selected]);

  async function findMarkets(url) {
    setError("");
    setResult(null);
    setSelected(null);
    setLoading(true);

    try {
      const response = await fetch(`/api/markets?url=${encodeURIComponent(url)}`);
      // javascript has to convert the json to a javascript object
      const data = await response.json();

      if (!response.ok) {
        setError(data.detail);
      } else if (data.markets.length === 0) {
        setError("This event has no open markets to check");
      } else {
        setResult(data);
        setSelected(data.markets.length === 1 ? data.markets[0] : null);
      }
    } catch {
      setError("PolyChecker isn't responding right now. Try again in a minute");
    } finally {
      setLoading(false);
    }
  }

  function handleSubmit(event) {
    event.preventDefault();
    findMarkets(link);
  }

  function tryExample() {
    setLink(EXAMPLE);
    findMarkets(EXAMPLE);
  }

  function startAgain() {
    scrollTo(linkBox.current);
    document.getElementById("link").focus({ preventScroll: true });
  }

  return (
    <main>
      <section className="hero" ref={linkBox}>
        <div className="hero-middle">
          <div>
            <Logo />
            <h1>PolyChecker</h1>
            <p className="tagline">
              See what a Polymarket trade would really cost and how similar markets turned out
            </p>
          </div>

          <form className="link-form" onSubmit={handleSubmit}>
            <label htmlFor="link">Paste a Polymarket link</label>
            <div className="link-row">
              <input
                id="link"
                value={link}
                onChange={(event) => setLink(event.target.value)}
                placeholder="https://polymarket.com/event/name-of-event"
                autoComplete="off"
                required
              />
              <button className="primary" disabled={loading}>
                {loading ? "Checking" : "Check it"}
              </button>
            </div>
            {error && <p className="error" role="alert">{error}</p>}
            <button type="button" className="text-button" onClick={tryExample} disabled={loading}>
              Try it with the 2028 Democratic nominee
            </button>
          </form>
        </div>
        <p className="disclaimer">{DISCLAIMER}</p>
      </section>

      {result && (
        <section className="results" ref={results} tabIndex={-1} aria-label="Results">
          {selected ? (
            <TradeForm
              key={selected.slug}
              event={result.event}
              market={selected}
              onChangeMarket={result.markets.length > 1 ? () => setSelected(null) : null}
            />
          ) : (
            <MarketList title={result.title} markets={result.markets} onSelect={setSelected} />
          )}

          <footer>
            <button type="button" className="primary again-button" onClick={startAgain}>
              Check another link
            </button>
            <p className="disclaimer">{DISCLAIMER}</p>
          </footer>
        </section>
      )}
    </main>
  );
}
