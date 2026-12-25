export function money(value) {
  return value.toLocaleString("en-US", { style: "currency", currency: "USD" });
}

export function wholeMoney(value) {
  return money(value).replace(/\.00$/, "");
}

export function volume(value) {
  return `$${value.toLocaleString("en-US", { notation: "compact", maximumFractionDigits: 1 })}`;
}

export function percent(value) {
  return `${(value * 100).toFixed(1)}%`;
}

export function chance(value) {
  return value < 0.01 || value > 0.99 ? `${(value * 100).toFixed(2)}%` : percent(value);
}

export function cents(value) {
  return `${(value * 100).toFixed(2)}¢`;
}

export function price(value) {
  return value < 0.01 || value > 0.99 ? cents(value) : `${(value * 100).toFixed(1)}¢`;
}
