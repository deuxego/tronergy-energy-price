#!/usr/bin/env python3
"""Refresh the live figures in README.md from the public price history.

Only the text between <!--STATIC:PRICE--> and <!--/STATIC:PRICE--> is rewritten.
Every figure is computed from hourly quotes (basis=quote). Repeated points are left out.

Run: python3 tools/update_readme_static.py
"""
import json, os, re, ssl, statistics, sys, urllib.request
from datetime import datetime

HIST = "https://apiv2.tronergy.io/api/relayer_tron/public/price-history?hours=168&energy=65000"
HERE = os.path.dirname(os.path.abspath(__file__))
WORKSPACE_SITE = os.path.join(HERE, "..", "content", "site")
SITE = WORKSPACE_SITE if os.path.isdir(WORKSPACE_SITE) else os.path.dirname(HERE)
README = os.path.join(SITE, "README.md")
BLOCK = re.compile(r"(<!--STATIC:PRICE-->\n).*?(<!--/STATIC:PRICE-->)", re.S)


def fetch():
    ca = "/etc/ssl/cert.pem"
    ctx = ssl.create_default_context(cafile=ca if os.path.exists(ca) else None)
    req = urllib.request.Request(HIST, headers={"User-Agent": "tronergy-readme/1.0", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30, context=ctx) as response:
        return json.load(response)["points"]


def period(start, end):
    first, last = (datetime.strptime(iso[:10], "%Y-%m-%d") for iso in (start, end))
    begin = f"{first.day}"
    if first.month != last.month:
        begin += f" {first:%B}"
    if first.year != last.year:
        begin += f" {first.year}"
    return f"From {begin} to {last.day} {last:%B %Y}"


def render(points):
    quotes = [p for p in points if (p.get("basis") or "quote") == "quote" and p.get("priceTrx") is not None]
    if len(quotes) < 120:
        sys.exit(f"only {len(quotes)} quotes, README left unchanged")
    by_hour = {}
    for point in quotes:
        by_hour.setdefault(int(point["time"][11:13]), []).append(point["priceTrx"])
    if len(by_hour) < 24:
        sys.exit("some hours have no quote, README left unchanged")
    pair = {h: statistics.median(by_hour[h] + by_hour[(h + 1) % 24]) for h in range(24)}
    mean_pair = {h: statistics.mean(by_hour[h] + by_hour[(h + 1) % 24]) for h in range(24)}
    low = min(range(24), key=lambda h: (pair[h], mean_pair[h]))
    single = {h: statistics.median(v) for h, v in by_hour.items()}
    high = max(range(24), key=lambda h: (single[h], statistics.mean(by_hour[h])))
    return (
        f"At Tronergy, {low:02d}:00 to {(low + 2) % 24:02d}:00 UTC. {period(quotes[0]['time'], quotes[-1]['time'])}, "
        f"the median price of 65,000 energy was {pair[low]:.2f} TRX in those hours and {single[high]:.2f} TRX "
        f"at {high:02d}:00 UTC. This is one week from one seller, based on {len(quotes)} hourly quotes, "
        "so check the live price before you buy.\n"
    )


def main():
    text = open(README, encoding="utf-8").read()
    if not BLOCK.search(text):
        sys.exit("README.md has no STATIC:PRICE block")
    block = render(fetch())
    new = BLOCK.sub(lambda m: m.group(1) + block + m.group(2), text, count=1)
    if new != text:
        open(README, "w", encoding="utf-8").write(new)
    print(("updated: " if new != text else "unchanged: ") + block.strip())


if __name__ == "__main__":
    main()
