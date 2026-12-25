#!/usr/bin/env python3
"""Refresh the public hourly price dataset on the microsite.

Fetches the public price-history endpoint (no key), aggregates 168 hourly
points by UTC hour of day and writes:
  data/tron-energy-price-hourly.json
  data/tron-energy-price-hourly.csv
  data/tron-energy-price-points.csv   every hour behind the averages, with its basis

Usage: python3 tools/update_hourly_dataset.py [--energy 65000] [--hours 168]
"""
import argparse, csv, json, os, re, ssl, sys, urllib.request
from collections import defaultdict
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, "content", "site") if os.path.isdir(os.path.join(ROOT, "content", "site")) else ROOT
OUT = os.path.join(SITE, "data")
API = "https://apiv2.tronergy.io/api/relayer_tron/public/price-history"


POINT_COLUMNS = ["hour_utc", "energy", "price_trx", "sun_per_energy", "basis", "observed", "source_url"]


def point_rows(points, energy, url):
    """One row per hour. Only basis=quote is a price we quoted in that hour; a carried hour repeats an older one."""
    rows = []
    for p in points:
        price = p.get("priceTrx")
        basis = p.get("basis") if price is not None else None
        rows.append([p["time"][:19] + "Z", energy, "" if price is None else price,
                     "" if price is None else p.get("sunPerEnergy"), basis or "none",
                     "yes" if basis == "quote" else "no", url])
    return rows


def render_html(data, rows, pts, gen, n_carried=0):
    """Rewrite the data.html tables and prose so the page always matches the CSV/JSON."""
    path = os.path.join(SITE, "data.html")
    if not os.path.exists(path):
        return None
    html = open(path).read()
    lo = min(rows, key=lambda r: r["avg_trx"])
    hi = max(rows, key=lambda r: r["avg_trx"])
    w = data.get("window") or {}
    d_from, d_to = w.get("from", "")[:10], w.get("to", "")[:10]

    # 1. hourly table body
    trs = []
    for r in rows:
        h = r["hour_utc"][:2]
        style = ' style="font-weight:700"' if r["hour_utc"] == lo["hour_utc"] else ""
        trs.append(f'<tr{style}><td>{h}:00\u2013{h}:59</td><td>{r["avg_trx"]:.4f}</td>'
                   f'<td>{r["min_trx"]:.4f}</td><td>{r["max_trx"]:.4f}</td><td>{r["samples"]}</td></tr>')
    tbody = "<tbody>\n" + "\n".join(trs) + "\n</tbody>"
    html, n1 = re.subn(r"(<thead><tr><th>UTC hour</th>.*?</thead>\n)<tbody>.*?</tbody>",
                       lambda m: m.group(1) + tbody, html, count=1, flags=re.S)

    # 2. 4-hour block table
    blocks = [("00:00\u201304:00", 0, 4), ("04:00\u201306:00", 4, 6), ("06:00\u201308:00", 6, 8),
              ("08:00\u201312:00", 8, 12), ("12:00\u201316:00", 12, 16),
              ("16:00\u201320:00", 16, 20), ("20:00\u201324:00", 20, 24)]
    by_hour = {int(r["hour_utc"][:2]): r["avg_trx"] for r in rows}
    bavg = []
    for label, a, b in blocks:
        v = [by_hour[h] for h in range(a, b) if h in by_hour]
        bavg.append((label, sum(v) / len(v) if v else None))
    known = [x for x in bavg if x[1] is not None]
    best = min(known, key=lambda x: x[1])
    btrs = []
    for label, v in known:
        style = ' style="font-weight:700"' if label == best[0] else ""
        btrs.append(f'<tr{style}><td>{label}</td><td>{v:.2f}</td><td>+{v - best[1]:.2f}</td></tr>')
    btrs = [t.replace("+0.00", "0.00") for t in btrs]
    html, n2 = re.subn(r"(<thead><tr><th>UTC window</th><th>Avg TRX / 65k</th><th>vs cheapest block</th></tr></thead>\n)<tbody>.*?</tbody>",
                       lambda m: m.group(1) + "<tbody>\n" + "\n".join(btrs) + "\n</tbody>", html, count=1, flags=re.S)
    pct = round((1 - best[1] / 6.5) * 100)
    html, n3 = re.subn(r"Cheapest block: [0-9:\u2013]+ UTC\. At that average, a transfer costs \d+% less than the 6\.5 TRX burned",
                       f"Cheapest block: {best[0]} UTC. At that average, a transfer costs {pct}% less than the 6.5 TRX burned", html, count=1)

    # 3. snapshot line
    snap = gen.replace("T", " ").replace("Z", " UTC")[:16] + " UTC"
    html, n4 = re.subn(r'<p class="muted">Hourly averages of 65,000 energy \(one USDT-TRC20 transfer\) by UTC hour of day\. Snapshot [^<]*</p>',
                       f'<p class="muted">Hourly averages of 65,000 energy (one USDT-TRC20 transfer) by UTC hour of day. Snapshot {snap} \u00b7 window {d_from} \u2192 {d_to} \u00b7 {len(pts)} hourly points.</p>', html, count=1)

    # 4. lead paragraph numbers
    html, n5 = re.subn(r"Over the 7 days to <strong>[^<]*</strong> the price of 65,000 energy averaged <strong>[^<]*</strong> \(low [0-9.]+\) and <strong>[^<]*</strong> \(high [0-9.]+\)",
                       f'Over the 7 days to <strong>{d_to}</strong> the price of 65,000 energy averaged <strong>{lo["avg_trx"]:.4f} TRX at {lo["hour_utc"][:2]}:00 UTC</strong> (low {lo["min_trx"]:.2f}) and <strong>{hi["avg_trx"]:.4f} TRX at {hi["hour_utc"][:2]}:00 UTC</strong> (high {hi["max_trx"]:.4f})', html, count=1)

    # 5. JSON-LD temporalCoverage / dateModified
    html, n6 = re.subn(r'"temporalCoverage":"[^"]*"', f'"temporalCoverage":"{d_from}/{d_to}"', html, count=1)
    html, n7 = re.subn(r'"dateModified":"[^"]*"', f'"dateModified":"{d_to}"', html, count=1)

    # 6. methodology line
    def fmt(ts):
        return ts[:10] + " " + ts[11:16] + " UTC" if ts else "?"
    html, n8 = re.subn(r"\(here [0-9]+ (?:hours?|hourly quote points), [^)]*\)", f"(here {len(pts)} hourly quote points, {fmt(w.get(chr(102)+chr(114)+chr(111)+chr(109), ''))} \u2192 {fmt(w.get('to', ''))})", html, count=1)
    html, n9 = re.subn(r"Snapshot taken \d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC by <code>tools/update_hourly_dataset\.py</code>",
                       f"Snapshot taken {snap} by <code>tools/update_hourly_dataset.py</code>", html, count=1)

    html, n10 = re.subn(r"\(\d+ carried points in this window repeat the previous quote and are excluded",
                        f"({n_carried} carried points in this window repeat the previous quote and are excluded", html, count=1)

    missed = [k for k, n in zip("tbody blocks cheapest-pct snapshot lead-para temporalCoverage dateModified method-window method-snapshot method-basis".split(), [n1, n2, n3, n4, n5, n6, n7, n8, n9, n10]) if n != 1]
    open(path, "w").write(html)
    return missed

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--energy", type=int, default=65000)
    ap.add_argument("--hours", type=int, default=168)
    a = ap.parse_args()
    url = f"{API}?hours={a.hours}&energy={a.energy}"
    # python.org macOS builds ship without root certs wired into OpenSSL
    ctx = ssl.create_default_context()
    try:
        ctx.load_default_certs()
    except Exception:
        pass
    if not os.environ.get("SSL_CERT_FILE") and os.path.exists("/etc/ssl/cert.pem"):
        ctx = ssl.create_default_context(cafile="/etc/ssl/cert.pem")
    with urllib.request.urlopen(url, timeout=30, context=ctx) as r:
        d = json.loads(r.read().decode())
    allp = [p for p in d["points"] if p.get("priceTrx") is not None]
    # basis=quote only: `carried` repeats the previous quote (an outage artefact) and
    # would count the same price twice-plus in the hour it lands in, skewing the average.
    pts = [p for p in allp if p.get("basis") == "quote"]
    n_carried = sum(p.get("basis") == "carried" for p in allp)
    by = defaultdict(list)
    for p in pts:
        by[int(p["time"][11:13])].append(float(p["priceTrx"]))
    rows = []
    for hr in range(24):
        v = by.get(hr, [])
        if not v:
            continue
        rows.append({
            "hour_utc": f"{hr:02d}:00",
            "avg_trx": round(sum(v) / len(v), 4),
            "min_trx": round(min(v), 4),
            "max_trx": round(max(v), 4),
            "samples": len(v),
            "avg_sun_per_energy": round(sum(v) / len(v) / a.energy * 1e6, 3),
        })
    gen = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = {
        "name": "Tronergy TRON energy price — hourly averages (65,000 energy)",
        "description": "Average, min and max price of 65,000 TRON energy (one USDT-TRC20 transfer) per UTC hour of day, aggregated from Tronergy's public hourly price-history API.",
        "source": url,
        "source_api": "https://apiv2.tronergy.io/api/relayer_tron/public/price-history",
        "generated_at": gen,
        "window": d.get("window"),
        "energy": a.energy,
        "interval": d.get("interval"),
        "basis": "quote only",
        "points_excluded_carried": n_carried,
        "units": {"price": "TRX per 65,000 energy", "sun_per_energy": "SUN (1e-6 TRX) per unit of energy"},
        "license": "CC BY 4.0 — attribution: Tronergy (tronergy.io), link https://tronergy.io",
        "hourly": rows,
    }
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "tron-energy-price-hourly.json"), "w") as f:
        json.dump(out, f, indent=2)
        f.write("\n")
    with open(os.path.join(OUT, "tron-energy-price-hourly.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["hour_utc", "avg_trx_per_65k", "min_trx_per_65k", "max_trx_per_65k", "samples", "avg_sun_per_energy"])
        for r in rows:
            w.writerow([r["hour_utc"], r["avg_trx"], r["min_trx"], r["max_trx"], r["samples"], r["avg_sun_per_energy"]])
    with open(os.path.join(OUT, "tron-energy-price-points.csv"), "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(POINT_COLUMNS)
        w.writerows(point_rows(d["points"], a.energy, url))
    missed = render_html(d, rows, pts, gen, n_carried)
    print("data.html rewrite:", "OK" if missed == [] else f"UNMATCHED {missed}")
    print(json.dumps({"generated_at": gen, "window": d.get("window"), "points": len(pts),
                      "points_excluded_carried": n_carried,
                      "rows": len(rows),
                      "cheapest_hour": min(rows, key=lambda r: r["avg_trx"]),
                      "dearest_hour": max(rows, key=lambda r: r["avg_trx"])}, indent=1))


if __name__ == "__main__":
    main()
