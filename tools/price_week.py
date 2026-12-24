#!/usr/bin/env python3
"""Recalculate the price figures of one week from a saved hourly file. Python standard library only.

  python3 tools/price_week.py data/fee-study/2026-12/tronergy-price-hourly.csv
"""
import csv, statistics, sys
from collections import defaultdict

WINDOWS = ((0, 4), (4, 6), (6, 8), (8, 12), (12, 16), (16, 20), (20, 24))


def figures(rows):
    """Hours marked `carried` repeat an older price, so they are counted but never averaged."""
    quoted = [(r["hour_utc"], float(r["trx_per_65000_energy"])) for r in rows if r["basis"] == "quote"]
    by_hour, by_day = defaultdict(list), defaultdict(list)
    for time, price in quoted:
        by_hour[int(time[11:13])].append(price)
        by_day[time[:10]].append(price)
    prices = [price for _, price in quoted]
    windows = {}
    for start, end in WINDOWS:
        found = [price for hour in range(start, end) for price in by_hour[hour]]
        if found:
            windows[f"{start:02d}:00-{end:02d}:00"] = {"average": statistics.mean(found), "low": min(found), "high": max(found), "hours": len(found)}
    return {
        "hours": len(rows), "quoted": len(quoted), "carried": len(rows) - len(quoted),
        "low": min(prices), "median": statistics.median(prices), "average": statistics.mean(prices), "high": max(prices),
        "largest_daily_ratio": max(max(day) / min(day) for day in by_day.values()),
        "windows": windows,
    }


def main(path):
    with open(path, encoding="utf-8", newline="") as handle:
        result = figures(list(csv.DictReader(handle)))
    windows = result.pop("windows")
    for name, value in result.items():
        print(f"{name}: {value:.4f}" if isinstance(value, float) else f"{name}: {value}")
    for name, w in windows.items():
        print(f"{name} UTC: average {w['average']:.3f}, low {w['low']:.3f}, high {w['high']:.3f} TRX, {w['hours']} hours")


if __name__ == "__main__":
    main(sys.argv[1])
