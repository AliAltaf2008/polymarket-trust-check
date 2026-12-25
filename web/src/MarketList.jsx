import { useState } from "react";

function formatPrice(price) {
  if (price === null) {
    return "no price";
  }
  const cents = price * 100;
  return cents < 1 ? `YES ${cents.toFixed(2)}¢` : `YES ${cents.toFixed(1)}¢`;
}

export default function MarketList({ markets, selected, onSelect }) {
  const [search, setSearch] = useState("");

  const shown = markets
    .filter((market) => market.question.toLowerCase().includes(search.trim().toLowerCase()))
    .sort((a, b) => (b.yes_price ?? -1) - (a.yes_price ?? -1));

  return (
    <section>
      <label htmlFor="search">Search {markets.length} markets</label>
      <input
        id="search"
        value={search}
        onChange={(event) => setSearch(event.target.value)}
      />

      {shown.length === 0 && <p>No markets match the search</p>}

      <ul>
        {shown.map((market) => (
          <li key={market.slug}>
            <button
              type="button"
              aria-pressed={selected?.slug === market.slug}
              onClick={() => onSelect(market)}
            >
              {market.question} {formatPrice(market.yes_price)}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
