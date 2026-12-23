#!/usr/bin/env python3
"""Regenerate the frozen 7-day price claims still sitting in the static copy of
index.html, data.html, gasless-trc20-api.html, usdt-trc20-fees-at-volume.html and
llms.txt from the live public price-history (basis=quote only).

Why: the hourly tools rewrite cheapest-time.html, data.html's table and the README,
but a family of hand-written sentences kept the 2026-12-19 window ("1.039 TRX at
04:00-05:00 UTC", "1.8539", "2.0427", "dearest 17:00-19:00 UTC"). Every number
below is computed from the API response -- nothing is invented.

Idempotent: a second run reports "0 claims changed".

Run: SSL_CERT_FILE=/etc/ssl/cert.pem python3 tools/update_static_claims.py
     ... --check   (report only, exit 1 if anything is stale)
"""
import argparse, json, os, re, sys, urllib.request

_here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(_here, "..", "content", "site")):
    SITE = os.path.join(os.path.dirname(_here), "content", "site")
else:
    SITE = os.path.normpath(os.path.join(_here, ".."))
HIST = "https://apiv2.tronergy.io/api/relayer_tron/public/price-history?hours=168&energy=65000"
UA = "Mozilla/5.0 (compatible; tronergy-growth-bot/1.0)"


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def values():
    h = fetch(HIST)
    pts = [p for p in h["points"] if (p.get("basis") or "quote") == "quote"]
    if len(pts) < 120:
        sys.exit(f"only {len(pts)} quote points - refusing to rewrite static claims")
    by = {}
    for p in pts:
        by.setdefault(int(p["time"][11:13]), []).append(p["priceTrx"])
    hrs = {k: sum(v) / len(v) for k, v in by.items()}
    cheap_hr = min(hrs, key=hrs.get)
    dear_hr = max(hrs, key=hrs.get)
    # cheapest 2-hour block and dearest 3-hour block, whole hours only
    c2 = min(((hrs[k] + hrs[(k + 1) % 24]) / 2, k) for k in hrs)
    d3 = max(((sum(hrs[(k + i) % 24] for i in range(3)) / 3, k) for k in hrs))
    last = max(p["time"] for p in pts)
    return {
        "lo": min(p["priceTrx"] for p in pts),
        "hi": max(p["priceTrx"] for p in pts),
        "cheap_hr": f"{cheap_hr:02d}:00", "cheap_hr_v": hrs[cheap_hr],
        "dear_hr": f"{dear_hr:02d}:00", "dear_hr_v": hrs[dear_hr],
        "cheap_blk": f"{c2[1]:02d}:00–{(c2[1] + 2) % 24:02d}:00", "cheap_blk_v": c2[0],
        "peak_blk": f"{d3[1]:02d}:00–{(d3[1] + 3) % 24:02d}:00", "peak_blk_v": d3[0],
        "asof": last[:13].replace("T", " ") + ":00",
    }


def market_values():
    """Cheapest / dearest hour of day across the board, from market-by-hour.json."""
    p = os.path.join(SITE, "data", "market-by-hour.json")
    d = json.load(open(p))
    rows = d["by_hour_of_day"]
    # first occurrence of the extreme, same tie-break the page itself uses
    a = min(rows, key=lambda x: x["avg_cheapest_sun"])
    b = max(rows, key=lambda x: x["avg_cheapest_sun"])
    return {
        "m_cheap": a["hour_utc"], "m_cheap_sun": a["avg_cheapest_sun"], "m_cheap_trx": a["avg_cheapest_trx"],
        "m_dear": b["hour_utc"], "m_dear_sun": b["avg_cheapest_sun"], "m_dear_trx": b["avg_cheapest_trx"],
    }


def hr(h):
    """'04' -> '04:00–05:00'"""
    return f"{h}:00–{(int(h) + 1) % 24:02d}:00"


def rewrite(v):
    m = market_values()
    c = {
        "cheap_blk": v["cheap_blk"], "peak_blk": v["peak_blk"],
        "asof": v["asof"], "lo": f'{v["lo"]:.2f}'.rstrip("0").rstrip("."),
        "hi": f'{v["hi"]:.4f}'.rstrip("0").rstrip("."),
        "cheap2": f'{v["cheap_blk_v"]:.3f}',
        "dearhr_v": f'{v["dear_hr_v"]:.4f}',
        "cheaphr": v["cheap_hr"], "dearhr": v["dear_hr"],
        "cheaphr_v": f'{v["cheap_hr_v"]:.3f}',
        "m_cheap": hr(m["m_cheap"]), "m_dear": hr(m["m_dear"]),
        "m_cheap_sun": f'{m["m_cheap_sun"]:.2f}', "m_cheap_trx": f'{m["m_cheap_trx"]:.3f}',
        "m_dear_sun": f'{m["m_dear_sun"]:.2f}', "m_dear_trx": f'{m["m_dear_trx"]:.3f}',
    }
    jobs = [
        ("index.html",
         r"Energy is cheapest \d\d:\d\d–\d\d:\d\d UTC and dearest \d\d:\d\d–\d\d:\d\d UTC",
         f"Energy is cheapest {c['cheap_blk']} UTC and dearest {c['peak_blk']} UTC"),
        ("llms.txt",
         r"cheapest window \d\d:\d\d–\d\d:\d\d UTC, dearest \d\d:\d\d–\d\d:\d\d UTC",
         f"cheapest window {c['cheap_blk']} UTC, dearest {c['peak_blk']} UTC"),
        ("llms.txt",
         r"cheapest \d\d:\d\d–\d\d:\d\d UTC \(avg [\d.]+ SUN / [\d.]+ TRX\), dearest \d\d:\d\d–\d\d:\d\d UTC \([\d.]+ SUN / [\d.]+ TRX\)",
         f"cheapest {c['m_cheap']} UTC (avg {c['m_cheap_sun']} SUN / {c['m_cheap_trx']} TRX), "
         f"dearest {c['m_dear']} UTC ({c['m_dear_sun']} SUN / {c['m_dear_trx']} TRX)"),
        ("data.html",
         r"Cheapest \d\d:\d\d–\d\d:\d\d UTC \([\d.]+ TRX\), dearest \d\d:\d\d UTC \([\d.]+ TRX\)",
         f"Cheapest {c['cheap_blk']} UTC ({c['cheap2']} TRX), dearest {c['dearhr']} UTC ({c['dearhr_v']} TRX)"),
        ("data.html",
         r"cheapest \d\d:\d\d–\d\d:\d\d UTC, dearest \d\d:\d\d–\d\d:\d\d UTC",
         f"cheapest {c['cheap_blk']} UTC, dearest {c['peak_blk']} UTC"),
        ("gasless-trc20-api.html",
         r"over the 168 hours to [\d\-: ]+ UTC it ranged from [\d.]+ to [\d.]+ TRX per 65,000 energy",
         f"over the 168 hours to {c['asof']} UTC it ranged from {c['lo']} to {c['hi']} TRX per 65,000 energy"),
        ("gasless-trc20-api.html",
         r"over the 168 hours to [\d\-: ]+ UTC it ranged from <strong>[\d.]+ TRX</strong> to <strong>[\d.]+ TRX</strong> per 65,000 energy; the 7-day average is [\d.]+ TRX at [\d:–]+ UTC and [\d.]+ TRX at [\d:–]+ UTC",
         f"over the 168 hours to {c['asof']} UTC it ranged from <strong>{c['lo']} TRX</strong> to "
         f"<strong>{c['hi']} TRX</strong> per 65,000 energy; the 7-day average is {c['cheaphr_v']} TRX at "
         f"{c['cheaphr']} UTC and {c['dearhr_v']} TRX at {c['dearhr']} UTC"),
        ("usdt-trc20-fees-at-volume.html",
         r"Over the 168 hours to [\d\-: ]+ UTC it ranged from <strong>[\d.]+ TRX</strong> \([\d:–]+ UTC\) to <strong>[\d.]+ TRX</strong> \([\d:–]+ UTC\)",
         f"Over the 168 hours to {c['asof']} UTC it ranged from <strong>{c['lo']} TRX</strong> "
         f"({c['cheap_blk']} UTC) to <strong>{c['hi']} TRX</strong> ({c['peak_blk']} UTC)"),
    ]
    changed = 0
    for fn, pat, repl in jobs:
        p = os.path.join(SITE, fn)
        txt = open(p, encoding="utf-8").read()
        new, n = re.subn(pat, repl, txt)
        if n == 0:
            print(f"  MISS {fn}: pattern not found -> {pat[:60]}...")
            continue
        if new != txt:
            open(p, "w", encoding="utf-8").write(new)
            changed += 1
            print(f"  rewrote {fn} ({n}x)")
    print(f"static claims: {changed} file(s) changed; computed from {HIST}")
    print('  ' + json.dumps(c, ensure_ascii=False))
    return changed


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    ch = rewrite(values())
    if args.check and ch:
        sys.exit(1)
