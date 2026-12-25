import { useState } from "react";
import Avatar from "./Avatar.jsx";
import { price, volume } from "./format.js";

export default function MarketList({ title, markets, onSelect }) {
  const [search, setSearch] = useState("");

  const wanted = search.trim().toLowerCase();
  const shown = markets
    .filter((market) => `${market.name} ${market.question}`.toLowerCase().includes(wanted))
    .sort((a, b) => (b.yes_price ?? -1) - (a.yes_price ?? -1));

  return (
    <div className="slide-in">
      <h2>Which market?</h2>
      <p className="muted">
        {title || "This event"} has {markets.length} markets. The highest YES prices are first.
      </p>

      <label htmlFor="search">Search by name</label>
      <input
        id="search"
        className="search"
        value={search}
        onChange={(event) => setSearch(event.target.value)}
        autoComplete="off"
      />

      {shown.length === 0 && <p>No markets match the search</p>}

      <ul className="market-list">
        {shown.map((market) => (
          <li key={market.slug}>
            <button type="button" className="market-row" onClick={() => onSelect(market)}>
              <Avatar name={market.name} image={market.image} />
              <span className="market-text">
                <span className="market-name">{market.name}</span>
                <span className="muted small">{volume(market.volume)} traded</span>
              </span>
              <span className="market-price">
                {market.yes_price === null ? "No price" : price(market.yes_price)}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
