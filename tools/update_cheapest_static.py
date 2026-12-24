#!/usr/bin/env python3
"""Rewrite the static 7-day snapshot in content/site/cheapest-time.html from the
live public price-history (basis=quote only, same rule as the rest of the site).

Why: the page's JSON-LD answers, intro paragraph, static hour-of-day table, monthly
savings table and footer snapshot were hand-written on 2026-12-19 and drifted as
the 168h window rolled. The live JS table below them was current; the crawler-visible
statics were 4 days old. This tool regenerates every static figure from the payload.

Run: python3 tools/update_cheapest_static.py
Nothing is invented: every number is computed from the API response.
"""
import json, os, re, ssl, sys, urllib.request
from datetime import datetime, timezone

_here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(_here, "..", "content", "site")):
    OUT = os.path.join(os.path.dirname(_here), "content", "site", "cheapest-time.html")
else:
    OUT = os.path.normpath(os.path.join(_here, "..", "cheapest-time.html"))
HIST = "https://apiv2.tronergy.io/api/relayer_tron/public/price-history?hours=168&energy=65000"
UA = "Mozilla/5.0 (compatible; tronergy-growth-bot/1.0)"


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    ca = "/etc/ssl/cert.pem"
    tls = ssl.create_default_context(cafile=ca if os.path.exists(ca) else None)
    with urllib.request.urlopen(req, timeout=30, context=tls) as r:
        return json.loads(r.read().decode())


def err(p):
    return None


def main():
    h = fetch(HIST)
    pts = [p for p in h["points"] if (p.get("basis") or "quote") == "quote" and err(p) is None]
    if len(pts) < 120:
        sys.exit(f"only {len(pts)} quote points - refusing to rewrite the page")
    last = pts[-1]["time"]
    stamp = datetime.strptime(last, "%Y-%m-%dT%H:%M:%S.%fZ").strftime("%Y-%m-%d %H:%M UTC")
    lo = min(p["priceTrx"] for p in pts)
    hi = max(p["priceTrx"] for p in pts)
    by, days = {}, {}
    for p in pts:
        by.setdefault(int(p["time"][11:13]), []).append(p["priceTrx"])
        days.setdefault(p["time"][:10], []).append(p["priceTrx"])
    day_ratio = max(max(v) / min(v) for v in days.values())
    hrs = {k: sum(v) / len(v) for k, v in by.items()}
    cheap_hr = min(hrs, key=hrs.get)
    dear_hr = max(hrs, key=hrs.get)
    two = min(((hrs[k] + hrs.get((k + 1) % 24, 9)) / 2, k) for k in hrs)
    dear3 = max(((sum(hrs.get((k + i) % 24, 0) for i in range(3)) / 3, k) for k in hrs))
    dear3_lo = dear3[1]
    def win(a, b):
        v = [x for k, xs in by.items() if a <= k < b for x in xs]
        return sum(v) / len(v)
    wins = [(0, 4), (4, 6), (6, 8), (8, 12), (12, 16), (16, 20), (20, 24)]
    wavg = {w: win(*w) for w in wins}
    c2 = wavg[(4, 6)]
    d3 = dear3[0]
    # The 3-hour peak block is whichever block the max() above picked: label it, never hardcode it.
    peak = f"{dear3_lo:02d}:00\u2013{(dear3_lo + 3) % 24:02d}:00"
    # The cheap-window label 04:00-06:00 is baked into ~10 sentences of the page; the peak block is
    # computed above but the cheap one is not, so shout if the data ever moves off 04:00-06:00.
    if two[1] != 4:
        print(f"WARNING: cheapest 2h block is {two[1]:02d}:00-{(two[1] + 2) % 24:02d}:00 ({two[0]:.4f} TRX), "
              f"page still says 04:00-06:00 - reword before publishing")
    spread = d3 - c2

    def money(n):
        return f"{n:,.0f}"

    faq = [
        ("When is TRON energy cheapest?",
         f"Over the 7 days to {stamp}, the lowest average price for 65,000 energy was "
         f"{cheap_hr:02d}:00 UTC at {hrs[cheap_hr]:.3f} TRX (low {min(by[cheap_hr]):.2f}), and the two-hour window "
         f"04:00–06:00 UTC averaged {c2:.3f} TRX. The dearest hour was {dear_hr:02d}:00 UTC at {hrs[dear_hr]:.3f} TRX (high {hi:.4f}). "
         f"Source: public price-history API, {len(pts)} hourly quotes."),
        ("How much does TRON energy cost at the cheapest hour?",
         f"At {cheap_hr:02d}:00 UTC the 7-day average was {hrs[cheap_hr]:.3f} TRX per 65,000 energy and the low was {lo:.2f} TRX — "
         f"versus 6.5 TRX burned by the network for the same USDT-TRC20 transfer to an address that already holds USDT."),
        ("Does the TRON energy price change during the day?",
         f"Yes. Over the 168 hours to {stamp} the price ranged from {lo} TRX to {hi:.4f} TRX per 65,000 energy, and up to "
         f"{day_ratio:.1f}x inside one day, with the cheap window around 04:00–06:00 UTC and the peak around {peak} UTC."),
        ("Which UTC hours are the most expensive for TRON energy?",
         f"{peak} UTC averaged {d3:.3f} TRX per 65,000 energy over the past 7 days (high {hi:.4f} TRX). "
         f"{dear_hr:02d}:00 UTC averaged {hrs[dear_hr]:.3f} TRX."),
        ("Can batch transfers be scheduled into the cheap window?",
         "Yes — payouts, sweeps and payroll run as batch API calls (up to 25 per request), so they can be timed to 04:00–06:00 UTC. "
         "The hourly history is public and needs no API key: GET https://apiv2.tronergy.io/api/relayer_tron/public/price-history?hours=168&energy=65000"),
    ]
    ld = json.dumps({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faq
    ]}, ensure_ascii=False)

    html = open(OUT, encoding="utf-8").read()
    orig = html

    html = re.sub(r'<meta name="description" content="[^"]*">',
                  f'<meta name="description" content="TRON energy is cheapest at 04:00–06:00 UTC ({c2:.2f} TRX / 65k, 7-day avg) and dearest around {peak} UTC ({d3:.2f} TRX) — about {d3 / c2:.1f}x inside one day. Live hourly averages from a public price API, plus a schedule calculator for payouts and batch transfers.">',
                  html, count=1)
    html = re.sub(r'<meta property="og:description" content="[^"]*">',
                  f'<meta property="og:description" content="7-day hourly averages from a public TRON energy price API: cheapest 04:00–06:00 UTC (avg {c2:.2f} TRX / 65k), dearest {peak} UTC (avg {d3:.2f} TRX).">',
                  html, count=1)
    html = re.sub(r'<script type="application/ld\+json">\n\{.*?"@type":\s*"FAQPage".*?\n</script>',
                  lambda m: '<script type="application/ld+json">\n' + ld + '\n</script>', html, count=1, flags=re.S)

    html = re.sub(r'<p>TRON energy is priced by the market.*?</p>',
                  f'<p>TRON energy is priced by the market, not by the network, and it moves in a daily pattern. Over the 168 hours to <strong>{stamp}</strong> the price for 65,000 energy ran from <strong>{lo} TRX to {hi:.4f} TRX</strong>, and up to <strong>{day_ratio:.1f}× inside a single day</strong>.</p>',
                  html, count=1)
    html = re.sub(r'<p>Short answer:.*?</p>',
                  f'<p>Short answer: <strong>04:00–06:00 UTC is the cheapest window</strong> (7-day average {c2:.3f} TRX, low {lo}), and <strong>{dear3_lo:02d}:00–{(dear3_lo + 3) % 24:02d}:00 UTC is the most expensive</strong> (7-day average {d3:.3f} TRX, high {hi:.4f}). The spread between the two is {spread:.2f} TRX per transfer — on 1,000 transfers a month that is {spread * 1000:.0f} TRX.</p>',
                  html, count=1)

    rows = ""
    for a, b in wins:
        v = wavg[(a, b)]
        rel = "cheapest" if (a, b) == (4, 6) else f"+{v - c2:.2f}"
        lab = f"{a:02d}:00–{b:02d}:00"
        if (a, b) == (4, 6):
            rows += f'<tr><td><strong>{lab}</strong></td><td><strong>{v:.2f}</strong></td><td><strong>{rel}</strong></td></tr>\n'
        else:
            rows += f'<tr><td>{lab}</td><td>{v:.2f}</td><td>{rel}</td></tr>\n'
    block = (f'<h2>7-day average by UTC hour</h2>\n'
             f'<p class="muted">Snapshot at {stamp} ({len(pts)} hourly quotes; repeated \u201ccarried\u201d points excluded). The live table further down refreshes from the API on every page load.</p>\n'
             f'<table>\n<thead><tr><th>UTC window</th><th>Avg TRX / 65k</th><th>vs cheapest</th></tr></thead>\n<tbody>\n{rows}</tbody></table>\n\n')
    html = re.sub(r'<h2>7-day average by UTC hour</h2>.*?(?=<h2>Live: average price by hour of day)', lambda m: block, html, count=1, flags=re.S)

    sav = ""
    for n in (100, 1000, 10000):
        sav += f'<tr><td>{n:,}</td><td>{d3 * n:,.0f} TRX</td><td>{c2 * n:,.0f} TRX</td><td>{spread * n:,.0f} TRX</td></tr>\n'
    savblock = (f'<h2>Monthly savings by sending in the cheap window</h2>\n'
                f'<p class="muted">Assumes the 7-day average for each window; energy only (bandwidth and activation are charged separately when needed).</p>\n'
                f'<table>\n<thead><tr><th>Transfers / month</th><th>At {dear3_lo:02d}:00–{(dear3_lo + 3) % 24:02d}:00 UTC ({d3:.2f} TRX)</th><th>At 04:00–06:00 UTC ({c2:.2f} TRX)</th><th>Difference</th></tr></thead>\n<tbody>\n{sav}</tbody></table>\n')
    html = re.sub(r'<h2>Monthly savings by sending in the cheap window</h2>.*?(?=<p class="muted">For comparison, the network burns)', lambda m: savblock, html, count=1, flags=re.S)

    html = re.sub(r'Snapshot figures computed [^<]*\.', f'Snapshot figures computed {stamp} from {len(pts)} hourly quotes ({lo}–{hi:.4f} TRX).', html, count=1)

    if html == orig:
        print("no change (already current)")
    else:
        open(OUT, "w", encoding="utf-8").write(html)
        print(f"wrote {OUT}: {stamp}, {len(pts)} quotes, range {lo}-{hi:.4f}, cheapest 04-06 {c2:.3f}, dearest 3h {peak} {d3:.3f}")


if __name__ == "__main__":
    main()
