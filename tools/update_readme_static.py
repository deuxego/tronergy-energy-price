#!/usr/bin/env python3
"""Keep the hardcoded numbers in README.md true (they are what search results show).

Two statements in README.md are hand-written quotes of live data and go stale:
  1. "Prices are market-based and move hourly: over the 7 days to <date> UTC the
     65,000-energy price ranged **A - B TRX**, with the low in the HH:00-HH:00 UTC
     hour and the high at HH:00 UTC."
  2. the cheapest-time row: "...cheapest window 04:00-06:00 UTC, dearest 17:00-19:00 UTC"

Both are recomputed here from the same basis=quote points the site uses
(price-history, 168h, shared with update_cheapest_static.py) and rewritten in place.
Also appends a row to the "What is here" table for any sitemap page missing from it.

Run: python3 tools/update_readme_static.py   (shares the SSL_CERT_FILE workaround)
"""
import json, os, re, sys, urllib.request
from datetime import datetime

HIST = "https://apiv2.tronergy.io/api/relayer_tron/public/price-history?hours=168&energy=65000"
HERE = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(HERE, "..", "content", "site")):
    SITE = os.path.join(HERE, "..", "content", "site")
else:
    SITE = os.path.dirname(HERE)
README = os.path.join(SITE, "README.md")
BASE = "https://deuxego.github.io/tronergy-energy-price/"

ROWS = {
    "market-by-hour.html": ("market-by-hour.html", "7 days of the whole TEnergy board by UTC hour: cheapest / median / max per hour, plus the Tronergy row"),
    "uptime.html": ("uptime.html", "Every hour of the price record, including the hours with no quote, and the uptime log of 2-hourly `/rate` probes"),
}


def main():
    req = urllib.request.Request(HIST, headers={"User-Agent": "Mozilla/5.0 (compatible; tronergy-growth-bot/1.0)",
                                                 "Accept": "application/json"})
    h = json.load(urllib.request.urlopen(req, timeout=30))
    pts = [p for p in h["points"] if (p.get("basis") or "quote") == "quote" and p.get("priceTrx") is not None]
    if len(pts) < 120:
        sys.exit(f"only {len(pts)} quote points - refusing to rewrite the README")
    lo = min(p["priceTrx"] for p in pts)
    hi = max(p["priceTrx"] for p in pts)
    by = {}
    for p in pts:
        by.setdefault(int(p["time"][11:13]), []).append(p["priceTrx"])
    hrs = {k: sum(v) / len(v) for k, v in by.items()}
    cheap = min(hrs, key=hrs.get)
    dearest = max(hrs, key=hrs.get)
    two_lo = min(((hrs[k] + hrs.get((k + 1) % 24, 9)) / 2, k) for k in hrs)[1]
    three_lo = max(((sum(hrs.get((k + i) % 24, 0) for i in range(3)) / 3, k) for k in hrs))[1]
    last = pts[-1]["time"]
    stamp = datetime.strptime(last, "%Y-%m-%dT%H:%M:%S.%fZ").strftime("%Y-%m-%d %H:%M UTC")

    html = open(README, encoding="utf-8").read()
    orig = html

    price_sentence = (
        f"Prices are market-based and move hourly: over the 7 days to {stamp} the\n"
        f"65,000-energy price ranged **{lo} – {hi:.4f} TRX**, with the low in the {cheap:02d}:00–{(cheap + 1) % 24:02d}:00 UTC\n"
        f"hour (7-day average {hrs[cheap]:.3f} TRX) and the high at {dearest:02d}:00 UTC (7-day average {hrs[dearest]:.3f} TRX).\n"
        f"({len(pts)} hourly quotes, `basis=quote`; repeated \u201ccarried\u201d points excluded.)"
    )
    # match the whole paragraph (up to the next heading) so the rewrite is idempotent whatever the tail says
    html, n1 = re.subn(r"Prices are market-based and move hourly:.*?(?=\n\n## )", lambda m: price_sentence, html, count=1, flags=re.S)

    html, n2 = re.subn(r"(cheapest window )\d\d:00–\d\d:00 UTC, dearest \d\d:00–\d\d:00 UTC",
                       lambda m: f"{m.group(1)}{two_lo:02d}:00–{(two_lo + 2) % 24:02d}:00 UTC, dearest {three_lo:02d}:00–{(three_lo + 3) % 24:02d}:00 UTC",
                       html, count=1)

    added = []
    for f, (href, desc) in ROWS.items():
        if f not in html:
            anchor = "\n\n[`llms.txt`]"
            row = f"| [`{f}`]({BASE}{href}) | {desc} |"
            if anchor in html:
                html = html.replace(anchor, "\n" + row + anchor, 1)
                added.append(f)
    open(README, "w", encoding="utf-8").write(html)
    print(f"README: price sentence {'updated' if n1 else 'NOT MATCHED'}, cheapest-time row {'updated' if n2 else 'NOT MATCHED'}, "
          f"rows added {added or 'none'}; range {lo}-{hi:.4f}, low {cheap:02d}Z, high {dearest:02d}Z, cheap2h {two_lo:02d}Z, peak3h {three_lo:02d}Z, {len(pts)} quotes")


if __name__ == "__main__":
    main()
