"""Do big markets really resolve YES more often than priced, or is it an effect of late trading?

Run from the project folder:   python -m small_market_test.volume_analyze

THE PROBLEM: over $500,000 of FINAL volume, YES wins about 3.8 points more often than priced. But
final volume includes the last week. If surprise YES results attract trading, they push their own
market over $500,000, and the group looks underpriced when it isn't.

THE RULE (written before any trade data was collected)
Group markets by the volume they had WHEN THE PRICE WAS TAKEN, which can't depend on the result.
Take those already over $500,000 then, and measure the YES gap (YES rate minus price), 95% range:
  REAL          the range is entirely above 0
  EXPLAINED     the range includes 0 and stays under +1.9 (half of 3.8)
  INCONCLUSIVE  anything else

RESULT ON DEC 25: REAL (+1.2, range +0.4 to +2.2), but the leftover gap came from a separate bias in
the record, fixed the same day: prices were counted back from the ACTUAL close. The first run read the
old record (data/trustcheck.backup9.db). Running this now uses the corrected prices.

Limits: markets that ended over $5,000,000 are not included. The downloads did not reach the bottom
of every volume slice, so markets are weighted by how much of their slice was covered.
"""
import math
import sqlite3

import numpy as np
import pandas as pd

from small_market_test.collect import make_cells

APP_DB, LATE_DB, FIRST_DB, NIGHT_DB = (
    "data/trustcheck.db", "data/late_volume.db", "data/small_market_prices.db", "data/overnight.db")
THRESHOLD, HALF_OF_GAP = 500_000, 1.9


def verdict(low, high):
    if low > 0:
        return "REAL"
    return "EXPLAINED" if high > 0 and high < HALF_OF_GAP else "INCONCLUSIVE"


def volume_unit(calibration):
    """Which count matches Polymarket's volume, and the factor to turn it into that volume."""
    best = None
    for unit in ("shares", "dollars"):
        ratio = calibration["volume"] / calibration[unit]
        ratio = ratio[np.isfinite(ratio)]
        middle = ratio.median()
        spread = (ratio / middle - 1).abs().median()      # typical distance from the middle ratio
        print(f"  {unit:<8} Polymarket's volume is {middle:.2f}x this count, typically within {100 * spread:.1f}%")
        if best is None or spread < best[2]:
            best = (unit, middle, spread)
    return best


def slice_weights():
    """{(slice bottom, year): weight}. Half covered means each market there counts double."""
    night = sqlite3.connect(f"file:{NIGHT_DB}?mode=ro", uri=True)
    progress = {(lo, start[:4]): (top, finished) for lo, start, top, finished in
                night.execute("SELECT volume_min, date_min, top, finished FROM progress")}
    night.close()
    weights = {}
    for lo, hi, start, _ in make_cells():
        top, finished = progress.get((lo, start[:4]), (lo, 1))
        covered = 1 if finished else math.log(hi / top) / math.log(hi / lo)
        weights[(lo, hi, start[:4])] = 1 / max(covered, 0.05)
    return weights


def weighted_gap(df, rng=None, n=10_000):
    """Weighted average gap and its 95% range, redrawing whole events."""
    df = df.assign(wg=df["weight"] * df["gap"])
    events = df.groupby("event_id")[["wg", "weight"]].sum().to_numpy()
    middle = events[:, 0].sum() / events[:, 1].sum()
    rng = rng or np.random.default_rng(0)
    draws = []
    for _ in range(n // 200):
        pick = events[rng.integers(0, len(events), size=(200, len(events)))].sum(axis=1)
        draws.append(pick[:, 0] / pick[:, 1])
    low, high = np.percentile(np.concatenate(draws), [2.5, 97.5])
    return middle, low, high


def load():
    app = sqlite3.connect(f"file:{APP_DB}?mode=ro", uri=True)
    markets = pd.read_sql_query("SELECT id, event_id, volume, ref_price, winner, end_date FROM markets "
        "WHERE ref_price IS NOT NULL", app)
    app.close()
    late = pd.read_sql_query("SELECT * FROM late", sqlite3.connect(f"file:{LATE_DB}?mode=ro", uri=True))
    df = markets.merge(late, on="id")
    df["event_id"] = df["event_id"].fillna(df["id"])
    df["gap"] = 100 * ((df["winner"] == "Yes") - df["ref_price"])
    weights = slice_weights()

    def weight(row):
        for (lo, hi, year), w in weights.items():
            if year == row["end_date"][:4] and lo <= row["volume"] <= hi:
                return w
        return 1.0

    df["weight"] = df.apply(weight, axis=1)
    return df


def show(name, df):
    if len(df) < 30:
        print(f"  {name:<44} too few ({len(df)})")
        return None
    middle, low, high = weighted_gap(df)
    print(f"  {name:<44} n {len(df):<5} {middle:+5.1f} ({low:+.1f} to {high:+.1f})")
    return middle, low, high


def main():
    df = load()
    print("HOW POLYMARKET COUNTS VOLUME (small markets read in full)")
    unit, factor, spread = volume_unit(df[(df["kind"] == "calibration") & (df["status"] == "complete")])
    print(f"  using {unit}")
    if spread > 0.1:
        print("  WARNING: neither count matches well, so the volumes below are rough")

    big = df[df["kind"] == "big"].copy()
    capped = big["status"] != "complete"
    print(f"\n{len(big)} big markets read; {capped.sum()} had too many late trades to finish and are left out")
    big = big[~capped]
    big["late"] = big[unit] * factor
    big["then"] = big["volume"] - big["late"]
    print(f"  late trading came to more than the whole volume in {(big['then'] < -0.05 * big['volume']).sum()}")

    print("\nYES RATE MINUS PRICE, in points (95% range)")
    show("over $500k at the END (what we saw)", big)
    main_result = show("already over $500k AT THE PRICE (the test)", big[big["then"] >= THRESHOLD])
    show("crossed $500k only afterwards", big[big["then"] < THRESHOLD])

    print("\nDOES A YES RESULT ATTRACT LATE TRADING? Share of volume after the price, long shots under 30c")
    long_shots = big[big["ref_price"] < 0.3]
    for winner in ("Yes", "No"):
        part = long_shots[long_shots["winner"] == winner]
        if len(part):
            print(f"  {winner:<3} won: {100 * (part['late'] / part['volume']).median():.0f}% late (n {len(part)})")

    print("\nTHE TEST IN PARTS OF THE DATA")
    then = big[big["then"] >= THRESHOLD]
    for year in ("2024", "2025", "2026"):
        show(year, then[then["end_date"].str[:4] == year])
    show("without weights", then.assign(weight=1.0))
    result = verdict(*main_result[1:]) if main_result else "INCONCLUSIVE"
    print(f"\nVERDICT: {result}")
    return result


if __name__ == "__main__":
    main()
