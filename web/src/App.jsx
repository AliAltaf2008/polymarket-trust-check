import { useState } from "react"
import MarketList from "./MarketList.jsx"
import TradeForm from "./TradeForm.jsx"

export default function App() {
  const [link, setLink] = useState("");
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState(null);

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    setResult(null);
    setSelected(null);

    try {
      const response = await fetch(`/api/markets?url=${encodeURIComponent(link)}`);
      // javascript has to convert the json to a javascript object
      const data = await response.json();
      
      if (response.ok) {
        setResult(data);

      } else {
        setError(data.detail);
      }

    } catch {
      setError("Could not reach the polychecker server")
    }

  }

  return (
    <main>
      <h1>PolyChecker</h1>
      <form onSubmit={handleSubmit}>
        <label htmlFor="link">Polymarket link</label>
        <input
          id="link"
          value={link}
          onChange={(event) => setLink(event.target.value)}
          placeholder="Polymarket link..."
          required
        />
        <button>Find Markets</button>
      </form>

      {error && <p role="alert">{error}</p>}
      {result && (
        <MarketList markets={result.markets} selected={selected} onSelect={setSelected} />
      )}
      {selected && (
        <TradeForm key={selected.slug} event={result.event} market={selected} />
      )}

      <p>Informational only, not advice</p>
    </main>
  )
}
