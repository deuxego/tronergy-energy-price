#!/usr/bin/env python3
"""Build who-pays-usdt-fees.html, tron-fee-statistics.html and data/tron-fee-statistics.csv.

Input: one folder per month in data/fee-study, written by tools/fee_study.py.
The study page shows the newest month. The statistics page keeps every month.

Run: python3 tools/build_fee_pages.py
"""
import csv, json, os
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STUDY = os.path.join(ROOT, "data", "fee-study")
BASE = "https://vladyslav-prytula.github.io/tronergy-energy-price/"
CC = "https://creativecommons.org/licenses/by/4.0/"
STYLE = """
:root{--bg:#fafaf8;--fg:#141416;--muted:#62626d;--line:#e6e6ea;--accent:#c2470a;--card:#fff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,sans-serif}
.wrap{max-width:820px;margin:0 auto;padding:36px 20px 60px}
h1{font-size:34px;line-height:1.15;margin:0 0 12px}h2{font-size:21px;margin:38px 0 10px}h3{font-size:17px;margin:26px 0 8px}
p{margin:0 0 14px}ul{margin:0 0 14px;padding-left:22px}li{margin:0 0 8px}.muted{color:var(--muted);font-size:14px}a{color:var(--accent)}
nav{font-size:14px;margin-bottom:22px;display:flex;flex-wrap:wrap;gap:4px 16px}nav a{color:var(--muted)}
.facts{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:22px 0}
.fact{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px}
.fact b{display:block;font-size:30px;line-height:1.15;margin-bottom:6px;font-variant-numeric:tabular-nums}.fact span{color:var(--muted);font-size:14px;line-height:1.4;display:block}
.scroll{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:12px}
table{border-collapse:collapse;width:100%;font-size:15px}th,td{padding:9px 12px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}
th{background:#f4f4f1;font-size:13px;color:var(--muted);font-weight:600}tr:last-child td{border-bottom:0}
.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
figure{margin:0;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px}figcaption{font-size:14px;color:var(--muted);margin-bottom:52px}
.plot{position:relative;height:190px;margin-left:34px;border-bottom:1px solid #b9b9c0}
.grid{position:absolute;left:0;right:0;border-top:1px solid var(--line)}.grid i{position:absolute;right:100%;margin-right:7px;top:-9px;font:12px/18px inherit;font-style:normal;color:var(--muted);font-size:12px}
.bars{position:absolute;inset:0;display:flex;gap:2px}.hour{flex:1;position:relative;outline-offset:-1px}
.hour i{position:absolute;bottom:0;left:0;right:0;margin:0 auto;max-width:22px;background:var(--accent);border-radius:4px 4px 0 0}
.hour:hover i,.hour:focus i{background:#8f3407}
.hour span{display:none;position:absolute;z-index:1;bottom:100%;left:50%;transform:translateX(-50%);background:var(--fg);color:#fff;font-size:12px;line-height:1.4;padding:6px 9px;border-radius:6px;white-space:nowrap;pointer-events:none}
.hour:hover span,.hour:focus span{display:block}.hour:nth-child(-n+5) span{left:0;transform:none}.hour:nth-last-child(-n+5) span{left:auto;right:0;transform:none}
.ticks{display:flex;gap:2px;margin:6px 0 0 34px;font-size:12px;color:var(--muted)}.ticks span{flex:1;min-width:0;text-align:center}
.btn{display:inline-block;margin:4px 8px 4px 0;background:var(--fg);color:#fff;padding:10px 15px;border-radius:10px;text-decoration:none;font-weight:600;font-size:15px}
code{background:#f1f1ee;padding:1px 5px;border-radius:4px;font-size:13px}pre{background:#141416;color:#f4f4f1;border-radius:12px;padding:14px;overflow:auto;font-size:13px}pre code{background:none;padding:0}
footer{margin-top:46px;border-top:1px solid var(--line);padding-top:16px;color:var(--muted);font-size:14px}
@media(max-width:620px){h1{font-size:28px}.facts{grid-template-columns:1fr}.fact{padding:14px 16px}.fact b{font-size:26px}th,td{padding:8px 9px}.ticks span:nth-child(3n+2),.ticks span:nth-child(3n+3){visibility:hidden}.ticks span{overflow:visible;white-space:nowrap}}
"""


def load():
    months = []
    for name in sorted(os.listdir(STUDY), reverse=True):
        folder = os.path.join(STUDY, name)
        if not os.path.isfile(os.path.join(folder, "summary.json")):
            continue
        month = {"id": name, "label": datetime.strptime(name, "%Y-%m").strftime("%B %Y")}
        for key, file in (("summary", "summary.json"), ("price", "tronergy-price.json"), ("network", "network.json")):
            with open(os.path.join(folder, file), encoding="utf-8") as handle:
                month[key] = json.load(handle)
        with open(os.path.join(folder, "by-hour.csv"), encoding="utf-8") as handle:
            month["hours"] = [{k: v if k == "hour_utc" else float(v) for k, v in row.items()} for row in csv.DictReader(handle)]
        months.append(month)
    return months


def when(iso, clock=False):
    moment = datetime.strptime(iso[:16], "%Y-%m-%dT%H:%M")
    return f"{moment.day} {moment:%B %Y}" + (f", {moment:%H:%M} UTC" if clock else "")


def span(start, end):
    first, last = when(start), when(end)
    if first[-4:] == last[-4:]:
        first = first[:-5]
        if first.split()[1] == last.split()[1]:
            first = first.split()[0]
    return f"{first} to {last}"


def pct(value, digits=1):
    return f"{value * 100:.{digits}f}%"


def million(value, digits=1):
    return f"{value / 1e6:.{digits}f}"


def page(file, title, description, data, body):
    schema = {"@context": "https://schema.org", "@type": "Dataset", "url": BASE + file, "license": CC,
              "isAccessibleForFree": True, "creator": {"@type": "Organization", "name": "Tronergy", "url": "https://tronergy.io"}, **data}
    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="icon" type="image/svg+xml" href="icon.svg">
<title>{title}</title>
<meta name="description" content="{description}">
<link rel="canonical" href="{BASE}{file}">
<link rel="sitemap" type="application/xml" href="{BASE}sitemap.xml">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{description}">
<meta property="og:type" content="article">
<style>{STYLE}</style>
<script type="application/ld+json">
{json.dumps(schema, ensure_ascii=False)}
</script>
</head>
<body>
<main class="wrap">
<nav><a href="index.html">Price today</a><a href="cheapest-time.html">Cheapest hours</a><a href="who-pays-usdt-fees.html">Who pays the USDT fee</a><a href="tron-fee-statistics.html">Fee statistics</a><a href="data.html">Price data</a></nav>
{body}
<footer>Published by <a href="https://tronergy.io">Tronergy</a>. We rent TRON energy, so we have an interest in this topic. Text and data: <a href="{CC}">CC BY 4.0</a>, credit Tronergy with a link to this page.</footer>
</main>
</body>
</html>
"""
    with open(os.path.join(ROOT, file), "w", encoding="utf-8") as handle:
        handle.write(html)


def chart(hours):
    shares = [(h["hour_utc"], h["burned_all"] / h["successful"], int(h["successful"])) for h in hours]
    top = 0.12 if max(s for _, s, _ in shares) > 0.1 else 0.1
    grid = "".join(f'<div class="grid" style="bottom:{line / top * 100:.1f}%"><i>{line * 100:.0f}%</i></div>' for line in (0.05, top))
    bars = "".join(
        f'<div class="hour" tabindex="0" role="img" aria-label="{hour} UTC: {pct(share)} of {count:,} transfers">'
        f'<i style="height:{share / top * 100:.1f}%"></i><span>{hour} UTC: {pct(share)}<br>{count:,} transfers read</span></div>'
        for hour, share, count in shares)
    ticks = "".join(f"<span>{hour[:2]}</span>" for hour, _, _ in shares)
    return (f'<figure><figcaption>Share of successful transfers that burned TRX for all of their energy, by hour of the day (UTC)</figcaption>'
            f'<div class="plot">{grid}<div class="bars">{bars}</div></div><div class="ticks" aria-hidden="true">{ticks}</div></figure>')


def bandwidth(s):
    t, days = s["totals"], s["paid_bandwidth_share_by_full_day"]
    good, paid, only = t["successful"], t["paid_bandwidth"], t["paid_bandwidth_only"]
    energy, net = t["trx_burned_for_energy"], t["trx_burned_for_bandwidth"]
    neither, both = t["burned_none"] - only, paid - only
    table = "".join(f'<tr><td>{name}</td><td class="num">{count:,}</td><td class="num">{pct(count / good, 2)}</td></tr>' for name, count in (
        ("Nothing for energy or bandwidth", neither), ("Bandwidth only", only),
        ("Energy only", good - paid - neither), ("Energy and bandwidth", both)))
    return f"""<h2 id="bandwidth">How often a transfer pays for bandwidth</h2>
<p>{pct(paid / good)} of successful transfers burned TRX for bandwidth. Among transfers that burned nothing for energy, it was {pct(only / t['burned_none'])}. So a wallet can have enough energy and still pay a fee.</p>
<div class="scroll"><table><thead><tr><th>TRX burned for</th><th class="num">Transfers</th><th class="num">Share</th></tr></thead><tbody>{table}</tbody></table></div>
<p style="margin-top:14px">Bandwidth is charged often, but it is the smaller cost. All direct USDT calls in the sample burned {energy:,.0f} TRX for energy and {net:,.0f} TRX for bandwidth. Energy was {pct(energy / (energy + net))} of the two together.</p>
<p>On the full UTC days in the sample, the share that paid for bandwidth was between {pct(days[0])} and {pct(days[1])}.</p>"""


def study(month):
    s, folder = month["summary"], f"data/fee-study/{month['id']}/"
    t = s["totals"]
    good = t["successful"]
    period, low, high = span(s["from_utc"], s["to_utc"]), *s["window_burn_trx_95"]
    low_hour, high_hour = (pick(month["hours"], key=lambda h: h["burned_all"] / h["successful"]) for pick in (min, max))
    rate = lambda h: pct(h["burned_all"] / h["successful"])
    rows = "".join(f'<tr><td>{name}</td><td class="num">{t[key]:,}</td><td class="num">{pct(t[key] / good, 2)}</td></tr>' for name, key in (
        ("Burned no TRX for energy", "burned_none"), ("Burned TRX for part of the energy", "burned_part"),
        ("Burned TRX for all of the energy", "burned_all")))
    hourly = "".join(f'<tr><td>{h["hour_utc"]}</td><td class="num">{h["successful"]:,.0f}</td><td class="num">{rate(h)}</td>'
                     f'<td class="num">{pct(h["to_address_without_usdt"] / h["successful"])}</td><td class="num">{h["trx_burned_for_energy"]:,.0f}</td></tr>'
                     for h in month["hours"])
    lead = "Most USDT transfers on TRON burn no TRX for energy. " if t["burned_none"] / good > 0.5 else ""
    between = s["successful_between_the_two_medians"]
    gap = f", and {between:,} successful transfers were in between" if between else ", with nothing in between"
    body = f"""<h1>Who pays TRON's USDT fee? One week, {t['calls']:,} calls</h1>
<p>{lead}We read {s['blocks_read']:,} blocks from {period} and counted every direct call to the USDT contract.</p>
<div class="facts">
<div class="fact"><b>{pct(t['burned_none'] / good)}</b><span>of successful transfers burned no TRX for energy</span></div>
<div class="fact"><b>{pct(t['burned_all'] / good)}</b><span>burned TRX for all of their energy</span></div>
<div class="fact"><b>{million(s['window_burn_trx'])} million</b><span>TRX burned for energy in the week (estimate)</span></div>
</div>
<ul>
<li>The {pct(t['burned_none'] / good)} used staked, delegated or rented energy. This counts transfers. Counted by energy, {pct(1 - s['share_of_energy_burned'])} was not paid with burned TRX.</li>
<li>{pct(t['to_address_without_usdt'] / good)} of successful transfers went to an address with no USDT. They need about twice the energy: {s['median_energy_to_address_without_usdt']:,} instead of {s['median_energy_to_holder']:,}.</li>
<li>{pct(t['out_of_energy'] / t['transfers'], 2)} of all transfers we read failed with OUT_OF_ENERGY.</li>
<li>In our sample, the 100 accounts that burned the most made up {pct(s['top_100_payers_share'])} of it.</li>
</ul>

<h2>How successful transfers paid for energy</h2>
<div class="scroll"><table><thead><tr><th>Result</th><th class="num">Transfers</th><th class="num">Share</th></tr></thead><tbody>{rows}</tbody></table></div>

{bandwidth(s)}

<h2>By hour of the day</h2>
<p>The share that burned TRX for all of its energy was lowest at {low_hour['hour_utc']} UTC ({rate(low_hour)}) and highest at {high_hour['hour_utc']} UTC ({rate(high_hour)}).</p>
{chart(month['hours'])}
<details style="margin-top:14px"><summary>Show the numbers for every hour</summary>
<div class="scroll" style="margin-top:12px"><table><thead><tr><th>Hour (UTC)</th><th class="num">Successful transfers read</th><th class="num">Burned for all energy</th><th class="num">To an address without USDT</th><th class="num">TRX burned in the sample</th></tr></thead><tbody>{hourly}</tbody></table></div></details>

<h2>Method</h2>
<p>We took one random block from every {s['blocks_in_window'] // s['blocks_read']}, between blocks {s['first_block']:,} and {s['last_block']:,}, and read all receipts. We counted transactions that call the USDT contract directly. {t['transfers']:,} of the {t['calls']:,} calls were transfers, and {good:,} of those succeeded.</p>
<p>The weekly burn is an estimate from the sample. Its 95% range is {million(low)} to {million(high)} million TRX. The 95% range for transfers that burned TRX for all of their energy is {pct(s['burned_all_share_95'][0])} to {pct(s['burned_all_share_95'][1])}.</p>
<p>A transfer counts as sent to an address without USDT when it used more than 100,000 energy. In this sample, the two typical amounts were about {round(s['median_energy_to_holder'], -3) // 1000},000 and about {round(s['median_energy_to_address_without_usdt'], -3) // 1000},000 energy{gap}.</p>

<h2>Limits</h2>
<ul>
<li>Calls made through other contracts, such as exchanges and wallets with their own contract, are not included.</li>
<li>The weekly burn estimate is for energy only. The bandwidth numbers are totals of the sample.</li>
<li>Extra fees for a memo or for several signatures are not counted.</li>
<li>The chain does not show whether delegated energy was rented or free.</li>
<li>One person can own many addresses, so an account is not a person or a company.</li>
<li>This is one week. Other weeks can differ.</li>
</ul>

<h2>Data and script</h2>
<p><a class="btn" href="{folder}by-hour.csv" download>Totals by hour (CSV)</a><a class="btn" href="{folder}by-result.csv" download>Totals by result (CSV)</a><a class="btn" href="{folder}by-block.csv" download>Totals by block (CSV)</a></p>
<p>The block file lists the {s['blocks_with_usdt_calls']:,} blocks that held USDT calls. {'One more block held none.' if s['blocks_read'] - s['blocks_with_usdt_calls'] == 1 else ''} You can read any of them again and compare. We publish totals only, no wallet addresses.</p>
<pre tabindex="0"><code>git clone https://github.com/vladyslav-prytula/tronergy-energy-price
cd tronergy-energy-price
python3 tools/fee_study.py check {folder}by-block.csv --blocks 20</code></pre>
<p>Our own price for each hour of that week, with the method and a case where another seller cost less, is in the <a href="https://github.com/vladyslav-prytula/tronergy-energy-price/tree/main/data/fee-study#our-price-by-hour">notes next to the data</a>.</p>
<p>See also the <a href="tron-fee-statistics.html">monthly TRON fee statistics</a>.</p>"""
    files = ["by-hour.csv", "by-result.csv", "by-block.csv"]
    page("who-pays-usdt-fees.html", f"Who Pays TRON's USDT Fee? One Week, {t['calls']:,} Calls",
         f"{pct(t['burned_none'] / good)} of USDT transfers on TRON burned no TRX for energy, {period}. Method, limits and CSV files.",
         {"name": "Who pays the TRON fee for USDT transfers", "temporalCoverage": f"{s['from_utc']}/{s['to_utc']}",
          "description": f"Totals from {s['blocks_read']:,} sampled TRON blocks: how direct USDT transfers paid for energy, by hour, by result and by block.",
          "variableMeasured": ["share of transfers that burned TRX for energy", "TRX burned for energy", "share of transfers that paid for bandwidth", "energy per transfer"],
          "distribution": [{"@type": "DataDownload", "encodingFormat": "text/csv", "contentUrl": BASE + folder + f} for f in files]}, body)


def statistics_rows(month):
    s, p, n = month["summary"], month["price"], month["network"]
    t = s["totals"]
    good = t["successful"]
    receipts, chain, ours = "Transfer receipts", "TRON chain parameters", "Tronergy price history"
    return [
        ("network_energy_price", "Network price of energy", n["energy_price_sun"], "sun", f"{n['energy_price_sun']} sun ({n['energy_price_sun'] / 1e6:g} TRX)", chain),
        ("network_bandwidth_price", "Network price of bandwidth", n["bandwidth_price_sun_per_byte"], "sun per byte", f"{n['bandwidth_price_sun_per_byte']:,} sun per byte", chain),
        ("energy_to_holder", "Energy for a USDT transfer to an address that holds USDT", s["median_energy_to_holder"], "energy", f"{s['median_energy_to_holder']:,}", receipts),
        ("energy_to_address_without_usdt", "Energy for a USDT transfer to an address without USDT", s["median_energy_to_address_without_usdt"], "energy", f"{s['median_energy_to_address_without_usdt']:,}", receipts),
        ("share_to_address_without_usdt", "Transfers to an address without USDT", round(t["to_address_without_usdt"] / good, 4), "share of successful transfers", pct(t["to_address_without_usdt"] / good), receipts),
        ("share_burned_all", "Transfers that burned TRX for all of their energy", round(t["burned_all"] / good, 4), "share of successful transfers", pct(t["burned_all"] / good), receipts),
        ("share_burned_none", "Transfers that burned no TRX for energy", round(t["burned_none"] / good, 4), "share of successful transfers", pct(t["burned_none"] / good), receipts),
        ("trx_burned_for_energy", "TRX burned for energy by direct USDT calls in the sample period", round(s["window_burn_trx"]), "TRX, estimate", f"{million(s['window_burn_trx'])} million TRX (95% range {million(s['window_burn_trx_95'][0])} to {million(s['window_burn_trx_95'][1])})", "Estimate from receipts"),
        ("tronergy_price_lowest", "Tronergy price for 65,000 energy, lowest", p["lowest_trx"], "TRX", f"{p['lowest_trx']:.2f} TRX", ours),
        ("tronergy_price_median", "Tronergy price for 65,000 energy, median", round(p["median_trx"], 4), "TRX", f"{p['median_trx']:.2f} TRX", ours),
        ("tronergy_price_highest", "Tronergy price for 65,000 energy, highest", p["highest_trx"], "TRX", f"{p['highest_trx']:.2f} TRX", ours),
    ]


def statistics(months):
    out, sections = [], []
    for month in months:
        s, p = month["summary"], month["price"]
        rows = statistics_rows(month)
        out += [{"month": month["id"], "sample_from_utc": s["from_utc"], "sample_to_utc": s["to_utc"], "number": key, "value": value, "unit": unit, "source": source}
                for key, _, value, unit, _, source in rows]
        table = "".join(f"<tr><td>{label}</td><td>{shown}</td><td class=\"muted\">{source}</td></tr>" for _, label, _, _, shown, source in rows)
        sections.append(f"""<h2 id="{month['id']}">TRON fees in {month['label']}</h2>
<p class="muted">Sample: {s['blocks_read']:,} blocks from {when(s['from_utc'], True)} to {when(s['to_utc'], True)}. Tronergy prices: {p['hourly_quotes']} hourly quotes from {span(p['from_utc'], p['to_utc'])}. Chain parameters read on {when(month['network']['read_at_utc'])}.</p>
<div class="scroll"><table><thead><tr><th>Number</th><th>Value</th><th>Source</th></tr></thead><tbody>{table}</tbody></table></div>""")
    with open(os.path.join(ROOT, "data", "tron-fee-statistics.csv"), "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, out[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(out)
    new = months[0]
    s = new["summary"]
    body = f"""<h1>TRON fee statistics: energy, USDT transfer cost and burned TRX</h1>
<p>These are measured numbers about TRON fees, with the method and a CSV file. The newest month is {new['label']}. Older months stay on this page.</p>
<p><a class="btn" href="data/tron-fee-statistics.csv" download>Download CSV</a></p>
{"".join(sections)}

<h2>What a USDT transfer burns without energy</h2>
<p>At the network price of {new['network']['energy_price_sun']} sun, a transfer to an address that holds USDT burns {s['median_energy_to_holder'] * new['network']['energy_price_sun'] / 1e6:.2f} TRX for energy. A transfer to an address without USDT burns {s['median_energy_to_address_without_usdt'] * new['network']['energy_price_sun'] / 1e6:.2f} TRX. Bandwidth is extra when the wallet has none left.</p>

<h2>How we measure</h2>
<p>We read random blocks spread evenly over the sample period from a public TRON node, and count only direct calls to the USDT contract. The full method is on <a href="who-pays-usdt-fees.html">Who pays TRON's USDT fee</a>.</p>

<h2>Limits</h2>
<ul>
<li>The {new['label']} numbers come from one week, not the whole month.</li>
<li>Calls made through other contracts and TRX burned for bandwidth are not included.</li>
<li>The price rows show only Tronergy's own public price. They are not a market price. Hours without a quote are left out.</li>
<li>Prices change during the day. For the price now, see <a href="index.html">TRON energy price today</a>.</li>
</ul>

<h2>Reuse</h2>
<p>You may reuse these numbers under CC BY 4.0. Please link to this page as the source.</p>"""
    page("tron-fee-statistics.html", f"TRON Fee Statistics: Energy, USDT Cost, Burned TRX ({new['label']})",
         f"Measured TRON fee numbers for {new['label']}: energy per USDT transfer, network price, share of transfers that burn TRX, and Tronergy's price range. With CSV.",
         {"name": "TRON fee statistics", "temporalCoverage": f"{months[-1]['summary']['from_utc']}/{s['to_utc']}",
          "description": "Energy per USDT transfer, network fee prices, share of transfers that burn TRX and Tronergy's price range, by month.",
          "distribution": [{"@type": "DataDownload", "encodingFormat": "text/csv", "contentUrl": BASE + "data/tron-fee-statistics.csv"}]}, body)


if __name__ == "__main__":
    found = load()
    study(found[0])
    statistics(found)
    print(f"built both pages from {len(found)} month(s), newest {found[0]['id']}")
