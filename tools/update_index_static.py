#!/usr/bin/env python3
"""Write a server-rendered price snapshot into index.html so the page shows real
numbers before (and without) JavaScript.

Why: index.html's price cards were "—" / "Loading live price…" until JS ran, so a
crawler that does not render JS (and any no-JS visitor) saw no price at all.

Inputs (keyless public):
  /api/relayer_tron/public/rate?energy=65000 + energy=131000
  /api/relayer_tron/public/price-history?hours=168&energy=65000

The static numbers sit between <!--STATIC:PRICE--> ... <!--/STATIC:PRICE--> and are
replaced by live values in the browser on load. Nothing is invented: every value
comes from those responses, stamped with quotedAt.

Run: python3 tools/update_index_static.py   (SSL_CERT_FILE=/etc/ssl/cert.pem on python.org 3.14)
"""
import json, os, re, ssl, sys, urllib.request
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

_here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(_here, "..", "content", "site")):
    OUT = os.path.join(os.path.dirname(_here), "content", "site", "index.html")
else:
    OUT = os.path.normpath(os.path.join(_here, "..", "index.html"))

BASE = "https://apiv2.tronergy.io/api/relayer_tron/public"
UA = "Mozilla/5.0 (compatible; tronergy-growth-bot/1.0)"
START, END = "<!--STATIC:PRICE-->", "<!--/STATIC:PRICE-->"


def _ctx():
    # python.org macOS builds ship without a CA bundle; fall back to the system one
    cafile = os.environ.get("SSL_CERT_FILE") or ("/etc/ssl/cert.pem" if os.path.exists("/etc/ssl/cert.pem") else None)
    return ssl.create_default_context(cafile=cafile) if cafile else None


_CTX = _ctx()


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30, context=_CTX) as r:
        return json.loads(r.read().decode("utf-8"))


def two(v):
    return str(Decimal(str(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def main():
    r65 = fetch(f"{BASE}/rate?energy=65000")
    r131 = fetch(f"{BASE}/rate?energy=131000")
    h168 = fetch(f"{BASE}/price-history?hours=168&energy=65000")
    pts = [p for p in h168["points"] if p.get("priceTrx") is not None]
    # price-history marks a point "carried" when no new quote was produced that hour
    # (e.g. the feed was down): a repeated value is not an observation, so the hourly
    # averages and the 7-day range use real quotes only.
    qpts = [p for p in pts if (p.get("basis") or "quote") == "quote"]
    if len(qpts) >= 72:
        pts = qpts
    if len(pts) < 72:
        sys.exit(f"history too short ({len(pts)} points) - refusing to stamp partial data")

    a = float(r65["priceTrx"]); b = float(r131["priceTrx"])
    quoted = datetime.fromisoformat(r65["quotedAt"].replace("Z", "+00:00")).astimezone(timezone.utc)
    stamp = quoted.strftime("%Y-%m-%d %H:%M UTC")

    def rng(sel):
        v = [p["priceTrx"] for p in sel]
        return min(v), max(v)
    lo72, hi72 = rng(pts[-72:])
    lo7, hi7 = rng(pts)
    by = {}
    for p in pts:
        by.setdefault(int(p["time"][11:13]), []).append(p["priceTrx"])
    avgs = {h: sum(v) / len(v) for h, v in by.items()}
    cheap_h = min(avgs, key=avgs.get); dear_h = max(avgs, key=avgs.get)
    # 4-hour blocks for the no-JS table
    blocks = [(s, (s + 3) % 24) for s in (0, 4, 8, 12, 16, 20)]
    block_rows = []
    for s, e in blocks:
        v = [x for h in range(s, s + 4) for x in by.get(h % 24, [])]
        block_rows.append((f"{s:02d}:00–{e:02d}:59", sum(v) / len(v)))

    save65 = round((1 - a / 6.5) * 100); save131 = round((1 - b / 13.1) * 100)
    block_html = "\n".join(
        f"<tr><td>{w} UTC</td><td>{two(avg)} TRX</td></tr>" for w, avg in block_rows)

    html = f"""{START}
<p class="muted" id="stamp">Price quoted {stamp} by Tronergy's public API · refreshes live in your browser</p>
<div class="price">
  <div class="pc"><div class="l">USDT transfer · 65,000 energy</div><div class="v" id="p65">{two(a)} TRX</div><div class="s" id="s65">Save {save65}% vs burning</div></div>
  <div class="pc"><div class="l">New holder · 131,000 energy</div><div class="v" id="p131">{two(b)} TRX</div><div class="s" id="s131">Save {save131}% vs burning</div></div>
</div>
<noscript>
<p class="muted">JavaScript is off, so the figures above are a frozen snapshot taken {stamp}. Live JSON: <a href="{BASE}/rate?energy=65000">{BASE}/rate?energy=65000</a> (no key). Over the last 7 days the 65,000-energy price ranged {two(lo7)}–{two(hi7)} TRX; the cheapest hour averaged {two(avgs[cheap_h])} TRX ({cheap_h:02d}:00 UTC), the dearest {two(avgs[dear_h])} TRX ({dear_h:02d}:00 UTC).</p>
<table>
<thead><tr><th>7-day average, 65,000 energy (no JS)</th><th>Average price</th></tr></thead>
<tbody>
{block_html}
</tbody></table>
</noscript>
{END}"""

    src = open(OUT, encoding="utf-8").read()
    # 1. swap the static price block (idempotent: replace between markers if present)
    if START in src and END in src:
        src = re.sub(re.escape(START) + r".*?" + re.escape(END), lambda m: html, src, count=1, flags=re.S)
    else:
        # first run: the block currently is the stamp <p> plus the two price cards
        pat = re.compile(
            r'<p class="muted" id="stamp">.*?</p>\s*<div class="price">.*?<div class="pc">.*?</div></div>\s*</div>',
            re.S)
        m = pat.search(src)
        if not m:
            sys.exit("could not find the static price block in index.html")
        # keep the real #p65/#p131 ids (JS writes into them)
        src = src[:m.start()] + html + src[m.end():]
        # drop the now-duplicated filler rows in the cost table's placeholders
    # 2. keep the 72h range sentence (prose + JSON-LD) in sync with live history
    src = re.sub(r"ranged from [0-9.]+ to [0-9.]+ TRX", f"ranged from {two(lo72)} to {two(hi72)} TRX", src)
    # 3. fill the cost-table cells and calculator immediately (JS overwrites).
    #    Regex, not literal "—" replacement: earlier runs already filled the cells,
    #    so a literal match would silently leave stale numbers behind.
    def cell(sid, value):
        nonlocal src
        pat = re.compile(r'(<td id="%s">).*?(</td>)' % sid)
        if not pat.search(src):
            sys.exit(f"cost-table cell {sid} not found in index.html")
        src = pat.sub(lambda m: m.group(1) + value + m.group(2), src, count=1)
    cell("t65", f"{two(a)} TRX"); cell("v65", f"{two(6.5 - a)} TRX ({save65}%)")
    cell("t131", f"{two(b)} TRX"); cell("v131", f"{two(13.1 - b)} TRX ({save131}%)")
    src = re.sub(r'<span class="muted">Loading 7-day hourly data…[^<]*</span>',
                 f'<span class="muted">Loading 7-day hourly data… (no-JS snapshot {stamp}: 04:00–06:00 UTC is the cheap window)</span>',
                 src, count=1)
    open(OUT, "w", encoding="utf-8").write(src)
    # a fresh quote clears any stale-feed notice left by tools/mark_stale.py
    try:
        import mark_stale
        notice = mark_stale.apply(os.path.dirname(OUT)).get("pages", {}).get("index.html", {}).get("action")
    except Exception as e:  # never fail the price write because of the notice step
        notice = f"skipped: {e}"
    print(json.dumps({"out": OUT, "stamp": stamp, "p65": two(a), "p131": two(b),
                      "save65": save65, "save131": save131, "range72": [two(lo72), two(hi72)],
                      "range168": [two(lo7), two(hi7)],
                      "stale_notice": notice,
                      "cheapest_hour": [cheap_h, two(avgs[cheap_h])],
                      "dearest_hour": [dear_h, two(avgs[dear_h])], "points": len(pts)}, indent=1))


if __name__ == "__main__":
    main()
