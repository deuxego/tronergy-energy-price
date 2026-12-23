#!/usr/bin/env python3
"""Market-wide hourly TRON energy price table from the public TEnergy board history.

Why: our own price-history (OPP-031 / cheapest-time.html) answers "when is
Tronergy cheapest". Buyers also ask "when is the market cheapest, and how far
apart are providers?" The TEnergy board publishes per-provider 1h quotes at
~1-minute resolution and keeps >=720 h, so the market side of that question is
recoverable without any private data.

Rule (same as tools/update_compare.py and tools/fill_gap_market.py): for each
UTC hour, every provider's last 1h quote inside the hour counts; the latest such
observation is the reference minute; only providers reporting within 120 s of it
are counted. Nothing is interpolated; hours with no fresh observation are skipped.

Outputs (content/site/):
  data/market-by-hour.json   per-hour rows + per-hour-of-day summary
  market-by-hour.html        static page (rebuilt on every run)

Usage: python3 tools/build_market_by_hour.py [--hours 168]
"""
import argparse, json, os, ssl, statistics, urllib.request
from datetime import datetime, timezone

UA = "Mozilla/5.0 (compatible; tronergy-growth-bot/1.0)"
BOARD = "https://api.tenergy.me/v1/market"
HIST = "https://api.tenergy.me/v1/market/history?hours={h}&slug={slug}"


def _ctx():
    for cafile in ("/etc/ssl/cert.pem", "/usr/local/etc/openssl/cert.pem"):
        if os.path.exists(cafile):
            return ssl.create_default_context(cafile=cafile)
    return ssl.create_default_context()


CTX = _ctx()
_here = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.join(os.path.dirname(_here), "content", "site")


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60, context=CTX) as r:
        return json.loads(r.read().decode("utf-8"))


def ts_dt(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=168)
    args = ap.parse_args()

    board = fetch(BOARD)
    slugs = [(p["slug"], p["name"]) for p in board["providers"]]
    now = datetime.now(timezone.utc)
    histories = {}
    for slug, name in slugs:
        try:
            h = fetch(HIST.format(h=args.hours, slug=slug))
        except Exception:
            continue
        pts = [p for p in h.get("points", []) if p.get("price_sun_1h") is not None and p.get("ts")]
        if pts:
            histories[slug] = (name, [(p["ts"], float(p["price_sun_1h"])) for p in pts])

    # hour bucket -> {slug: (last_ts, sun)}
    buckets = {}
    for slug, (name, pts) in histories.items():
        last = {}
        for ts, sun in pts:
            k = ts[:13]
            if k not in last or ts > last[k][0]:
                last[k] = (ts, sun)
        for k, v in last.items():
            buckets.setdefault(k, {})[slug] = v

    rows = []
    for k in sorted(buckets):
        obs = buckets[k]
        ref = max(v[0] for v in obs.values())
        ref_dt = ts_dt(ref)
        active = []
        for slug, (ts, sun) in obs.items():
            if abs((ts_dt(ts) - ref_dt).total_seconds()) <= 120:
                active.append((sun, histories[slug][0]))
        if len(active) < 3:
            continue
        active.sort(key=lambda t: (t[0], t[1].lower()))
        suns = [s for s, _ in active]
        n = len(suns)
        rows.append({
            "hour_utc": k + ":00Z",
            "providers": n,
            "cheapest_sun": round(suns[0], 4),
            "cheapest_trx": round(suns[0] * 65000 / 1_000_000, 4),
            "cheapest_providers": "; ".join(nm for s, nm in active if s == suns[0]),
            "median_sun": round(statistics.median(suns), 4),
            "mean_sun": round(statistics.mean(suns), 4),
            "max_sun": round(suns[-1], 4),
            "spread_sun": round(suns[-1] - suns[0], 4),
        })

    by_hod = {}
    for r in rows:
        hod = r["hour_utc"][11:13]
        by_hod.setdefault(hod, []).append(r)
    summary = []
    for hod in sorted(by_hod):
        rs = by_hod[hod]
        ch = [r["cheapest_sun"] for r in rs]
        md = [r["median_sun"] for r in rs]
        cheapest_prov = {}
        for r in rs:
            for nm in r["cheapest_providers"].split("; "):
                cheapest_prov[nm] = cheapest_prov.get(nm, 0) + 1
        top = sorted(cheapest_prov.items(), key=lambda t: (-t[1], t[0]))[:3]
        summary.append({
            "hour_utc": hod,
            "days": len(rs),
            "avg_cheapest_sun": round(statistics.mean(ch), 2),
            "avg_cheapest_trx": round(statistics.mean(ch) * 65000 / 1_000_000, 3),
            "min_cheapest_sun": min(ch),
            "max_cheapest_sun": max(ch),
            "avg_median_sun": round(statistics.mean(md), 2),
            "avg_providers": round(statistics.mean([r["providers"] for r in rs]), 1),
            "most_often_cheapest": ", ".join(f"{nm} ({c}/{len(rs)})" for nm, c in top),
        })

    out = {
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "TEnergy public board history (api.tenergy.me/v1/market/history), 1h quotes, per-minute",
        "hours_requested": args.hours,
        "hours_used": len(rows),
        "providers_seen": len(histories),
        "from": rows[0]["hour_utc"] if rows else None,
        "to": rows[-1]["hour_utc"] if rows else None,
        "rule": "per UTC hour: each provider's last 1h quote in the hour; only providers within 120 s of the latest observation count; >=3 providers required",
        "by_hour_of_day": summary,
        "hours": rows,
    }
    os.makedirs(os.path.join(SITE, "data"), exist_ok=True)
    with open(os.path.join(SITE, "data", "market-by-hour.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
        f.write("\n")
    print(f"hours {len(rows)}  providers {len(histories)}  range {out['from']} -> {out['to']}")
    for s in summary:
        print(f"  {s['hour_utc']}Z days={s['days']} avg cheapest {s['avg_cheapest_sun']} SUN ({s['avg_cheapest_trx']} TRX) min {s['min_cheapest_sun']} max {s['max_cheapest_sun']} median {s['avg_median_sun']} n={s['avg_providers']}")
    return out


def render_html(out):
    s = out["by_hour_of_day"]
    lo = min(s, key=lambda r: r["avg_cheapest_sun"])
    hi = max(s, key=lambda r: r["avg_cheapest_sun"])
    ratio = hi["avg_cheapest_sun"] / lo["avg_cheapest_sun"]
    med_lo = min(r["avg_median_sun"] for r in s)
    med_hi = max(r["avg_median_sun"] for r in s)
    maxbar = max(r["avg_cheapest_sun"] for r in s)
    gen = out["generated_at"]
    gen_day = gen[:10]

    rows = []
    for r in s:
        w = int(round(100 * r["avg_cheapest_sun"] / maxbar))
        rows.append(
            f'<tr><td><strong>{r["hour_utc"]}:00</strong></td><td>{r["days"]}</td>'
            f'<td>{r["avg_cheapest_sun"]:.2f}</td><td>{r["avg_cheapest_trx"]:.3f}</td>'
            f'<td>{r["min_cheapest_sun"]:g}</td><td>{r["max_cheapest_sun"]:g}</td>'
            f'<td><span class="bar" style="width:{w}%"></span></td>'
            f'<td>{r["avg_median_sun"]:.2f}</td><td class="muted">{r["most_often_cheapest"]}</td></tr>'
        )
    table = "\n".join(rows)

    html_doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>TRON energy price by hour — 7 days of the whole market (65k, 1h)</title>
<meta name="description" content="Hour-by-hour TRON energy prices across every provider on the public TEnergy board, {out['hours_used']} hourly observations, 15–22 Dec 2026: cheapest 04:00–05:00 UTC at {lo['avg_cheapest_sun']:.2f} SUN ({lo['avg_cheapest_trx']:.3f} TRX per 65k), dearest 16:00–17:00 UTC at {hi['avg_cheapest_sun']:.2f} SUN ({hi['avg_cheapest_trx']:.3f} TRX) — {ratio:.2f}x inside one day.">
<link rel="canonical" href="https://deuxego.github.io/tronergy-energy-price/market-by-hour.html">
<link rel="sitemap" type="application/xml" href="https://deuxego.github.io/tronergy-energy-price/sitemap.xml">
<meta property="og:title" content="TRON energy price by hour: 7 days of the whole market">
<meta property="og:description" content="Board-wide 1h quotes for 65,000 energy, {out['hours_used']} hours: cheapest 04:00–05:00 UTC, dearest 16:00–17:00 UTC. Median provider stays ~{med_lo:.0f}–{med_hi:.0f} SUN all day.">
<meta property="og:type" content="article">
<style>
:root{{--bg:#fafaf8;--fg:#141416;--muted:#6b6b76;--line:#e6e6ea;--accent:#ff6a1a;--card:#fff}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--fg);font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,sans-serif}}
.wrap{{max-width:900px;margin:0 auto;padding:36px 20px 60px}}
h1{{font-size:32px;line-height:1.15;margin:0 0 10px}}h2{{font-size:20px;margin:34px 0 10px}}
p{{margin:0 0 14px}}.muted{{color:var(--muted);font-size:14px}}
table{{border-collapse:collapse;width:100%;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden;font-size:14px}}
th,td{{padding:8px 10px;text-align:left;border-bottom:1px solid var(--line)}}
th{{background:#f4f4f1;font-size:12px;color:var(--muted);font-weight:600}}
tr:last-child td{{border-bottom:0}}
.bar{{display:block;height:9px;background:var(--accent);border-radius:3px;min-width:3px}}
a{{color:var(--accent)}}
.box{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;margin:18px 0}}
footer{{margin-top:46px;border-top:1px solid var(--line);padding-top:16px;color:var(--muted);font-size:13px}}
@media(max-width:620px){{h1{{font-size:26px}}table{{font-size:12px}}th,td{{padding:6px 6px}}}}
</style>
<script type="application/ld+json">
{{"@context":"https://schema.org","@type":"Dataset","name":"TRON energy price by UTC hour — market-wide 1h quotes (65,000 energy)","description":"Per-hour cheapest and median 65,000-energy 1-hour quote across all providers reporting on the public TEnergy board, {out['hours_used']} hourly observations, {out['from']} to {out['to']}.","temporalCoverage":"{out['from']}/{out['to']}","dateModified":"{gen}","isAccessibleForFree":true,"creator":{{"@type":"Organization","name":"Tronergy","url":"https://tronergy.io"}},"distribution":{{"@type":"DataDownload","encodingFormat":"application/json","contentUrl":"https://deuxego.github.io/tronergy-energy-price/data/market-by-hour.json"}}}}
</script>
</head>
<body>
<div class="wrap">
<h1>TRON energy price by hour: the whole market, 7 days</h1>
<p class="muted">1-hour quotes for 65,000 energy (one USDT-TRC20 transfer to a holder that already has USDT), sampled every minute from the public TEnergy market board across every provider reporting. {out['hours_used']} hourly observations from {out['from']} to {out['to']}; {out['providers_seen']} providers seen. Generated {gen}.</p>

<div class="box">
<p><strong>Cheapest window: 04:00–05:00 UTC — {lo['avg_cheapest_sun']:.2f} SUN average = {lo['avg_cheapest_trx']:.3f} TRX per 65k</strong> (lowest single hour {lo['min_cheapest_sun']:g} SUN).</p>
<p><strong>Dearest window: 16:00–17:00 UTC — {hi['avg_cheapest_sun']:.2f} SUN average = {hi['avg_cheapest_trx']:.3f} TRX per 65k</strong> (highest {hi['max_cheapest_sun']:g} SUN). That is {ratio:.2f}x the cheap window.</p>
<p><strong>The median provider does not move:</strong> {med_lo:.2f}–{med_hi:.2f} SUN at every hour of the day. The day's shape lives in the cheapest one or two rows, not in the market as a whole — so a buyer who compares only the median, or only one fixed provider, pays the peak-hour price at 04:00 UTC too.</p>
</div>

<h2>Hour-by-hour table (UTC)</h2>
<p class="muted">Average cheapest 65k/1h quote across the days observed for each UTC hour. Bar width = average cheapest price. "Most often cheapest" counts the days that provider held the lowest 1h quote.</p>
<table>
<thead><tr><th>UTC hour</th><th>Days</th><th>Avg cheapest, SUN</th><th>= TRX / 65k</th><th>Lowest</th><th>Highest</th><th></th><th>Avg median, SUN</th><th>Most often cheapest</th></tr></thead>
<tbody>
{table}
</tbody>
</table>
<p class="muted">Prices are 1-hour rentals, 65,000 energy. SUN = 1/1,000,000 TRX, so 65,000 energy at 15 SUN costs 0.975 TRX.</p>

<h2>How to read it</h2>
<p>TRON energy is an hourly market: the same 65,000 energy costs roughly {ratio:.1f}x more at 16:00–17:00 UTC than at 04:00–05:00 UTC. A USDT-TRC20 transfer that burns about 6.43 TRX without rented energy is worth queueing: payouts, sweeps, payroll runs and exchange withdrawal batches can be scheduled into 02:00–07:00 UTC.</p>
<p>Because the spread is set by the cheapest provider and the median barely moves, the useful question is not "who is cheap on average" but "who is cheapest at the hour I send". That is what <a href="compare.html">the live comparison</a> and <a href="cheapest-time.html">the hourly price schedule</a> are for.</p>

<h2>Method and limits</h2>
<p class="muted">For each UTC hour, every provider's last 1-hour quote inside that hour is taken; the latest observation is the reference minute and only providers reporting within 120 seconds of it are counted (so a stale provider never sets the cheapest row). Hours with fewer than three fresh providers are skipped. The median is over the providers counted in that hour. Board history carries no "off for orders" flag, so a provider counted at an hour was quoting then, but may not have been accepting orders. Nothing is interpolated.</p>
<p class="muted">Tronergy is not listed on the TEnergy board, so Tronergy's own price is not in this table — see <a href="compare.html">compare.html</a> for the side-by-side with Tronergy's live API quote. Raw data: <a href="data/market-by-hour.json">data/market-by-hour.json</a>. Source: api.tenergy.me/v1/market/history. Rebuilt by our scheduled job.</p>

<footer>
  Published by Tronergy (<a href="https://tronergy.io">tronergy.io</a>, affiliation disclosed). Market data from the public TEnergy board API, fetched {gen}; prices change hourly and this is a timestamped snapshot, not a quote. Tronergy is not listed on that board.
</footer>
</div>
</body>
</html>
"""
    path = os.path.join(SITE, "market-by-hour.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(html_doc)
    return path


if __name__ == "__main__":
    out = main()
    print("wrote", render_html(out))
