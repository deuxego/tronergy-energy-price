#!/usr/bin/env python3
"""Regenerate content/site/compare.html from live public data.

Inputs (both keyless, verified public):
  https://api.tenergy.me/v1/market                       -> all board providers
  https://apiv2.tronergy.io/api/relayer_tron/public/rate?energy=65000 -> Tronergy
  https://apiv2.tronergy.io/api/relayer_tron/public/price-history?hours=168&energy=65000

Run: python3 tools/update_compare.py   (set SSL_CERT_FILE=/etc/ssl/cert.pem on python.org 3.14)
Nothing is invented: every number in the page comes from these three responses.
"""
import json, os, re, ssl, sys, urllib.request
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

# Works from two places: the workspace (tools/update_compare.py) and the site repo
# (tools/update_compare.py inside content/site). OUT is the compare.html to regenerate.
_here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(_here, "..", "content", "site")):
    ROOT = os.path.dirname(_here)
    OUT = os.path.join(ROOT, "content", "site", "compare.html")
else:
    ROOT = os.path.dirname(os.path.dirname(_here))
    OUT = os.path.join(_here, "..", "compare.html")
BOARD = "https://api.tenergy.me/v1/market"
RATE = "https://apiv2.tronergy.io/api/relayer_tron/public/rate?energy=65000"
HIST = "https://apiv2.tronergy.io/api/relayer_tron/public/price-history?hours=168&energy=65000"
UA = "Mozilla/5.0 (compatible; tronergy-growth-bot/1.0)"


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def two_dp(v):
    """Round half-up to 2 decimals (2.925 -> 2.93), never banker's rounding."""
    return str(Decimal(str(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def sun_str(v):
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return s


def trx_65k(sun):
    return sun * 65000 / 1_000_000


def ordinal(n):
    if 10 <= n % 100 <= 20:
        suf = "th"
    else:
        suf = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


GUARANTEE_TRX = 0.05

# Public-feed outages, recorded so the archive can say *why* an hour is empty.
# Only hours inside an outage window are given the outage wording.
OUTAGE_NOTES = [
    {"start": "2026-12-20T17:00Z", "end": "2026-12-21T07:00Z",
     "text": "apiv2.tronergy.io returned 502 on every path from 2026-12-20 18:13Z until "
             "2026-12-21 09:01Z; our 168h price-history records 17:00-07:00 UTC as \"carried\" "
             "(the 16:10Z quote repeated, no new quote produced), so no Tronergy quote exists for "
             "those hours and none can be recovered later"},
]


def archive_block(rows_out, now_utc=None, gap_market=None):
    """Render the hourly-archive table + summary from the archive rows.

    Pure function (no network): every figure comes from the CSV rows. Hours
    between the first and the last row that have no snapshot at all (e.g. the
    public API was down then) are shown as "no snapshot" rows - nothing is
    estimated, interpolated or invented. Returns (table_html, summary_html,
    missing_hours, stats).
    """
    cheapest_hours, exposed_hours = 0, 0

    def _num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    def _row_html(r):
        gv = _num(r.get("gap_to_cheapest_trx"))
        gv = 0.0 if gv is None else gv
        held = gv <= GUARANTEE_TRX + 1e-9
        rank = r.get("rank_if_listed", "")
        rank_txt = "1st" if str(rank) == "1" else (ordinal(int(rank)) if str(rank).isdigit() else "\u2014")
        rec = str(r.get("reconstructed", "")).lower() == "yes"
        return (f'<tr{" style=\"background:#f6f9f4\"" if rec else ""}>'
                f'<td>{r["hour_utc"][:10]} {r["hour_utc"][11:16]} UTC{" \u2020" if rec else ""}</td>'
                f'<td>{r["cheapest_sun"]}</td><td>{r["cheapest_providers"]}</td>'
                f'<td>{r["median_sun"]}</td><td>{r["tronergy_sun"]}</td>'
                f'<td>{r["tronergy_trx_65k"]}</td><td>{rank_txt} of {r.get("rows_compared", "")}</td>'
                f'<td>{gv:+.4f}</td>'
                f'<td>{"held" if held else "exposed"}</td></tr>')

    for r in rows_out:
        gv = _num(r.get("gap_to_cheapest_trx"))
        gv = 0.0 if gv is None else gv
        if gv <= 0:
            cheapest_hours += 1
        if gv > GUARANTEE_TRX + 1e-9:
            exposed_hours += 1

    def _hour_key(h):
        return datetime.strptime(h[:13], "%Y-%m-%dT%H").replace(tzinfo=timezone.utc)

    present = {r["hour_utc"] for r in rows_out}
    missing_hours = []
    if rows_out:
        # The window runs to the last archived row, or to the last fully-elapsed
        # UTC hour (whichever is later): an hour that has already finished and
        # still has no snapshot is shown as a gap rather than silently skipped.
        end_h = _hour_key(rows_out[-1]["hour_utc"])
        now = now_utc or datetime.now(timezone.utc)
        last_full = now.replace(minute=0, second=0, microsecond=0) - __import__("datetime").timedelta(hours=1)
        if last_full > end_h:
            end_h = last_full
        cur = _hour_key(rows_out[0]["hour_utc"])
        while cur <= end_h:
            k = cur.strftime("%Y-%m-%dT%H:00Z")
            if k not in present:
                missing_hours.append(k)
            cur += __import__("datetime").timedelta(hours=1)

    def _gap_row(k):
        gm = (gap_market or {}).get(k)
        if gm:
            # Market side recorded (TEnergy per-provider history); no Tronergy quote exists for the hour.
            return (f'<tr style="background:#fafaf8;color:#6b6b76"><td>{k[:10]} {k[11:16]} UTC \u2021</td>'
                    f'<td>{gm["cheapest_sun"]}</td><td>{gm["cheapest_providers"]}</td>'
                    f'<td>{gm["median_sun"]}</td><td>\u2014</td><td>\u2014</td>'
                    f'<td>\u2014</td><td>\u2014</td><td>n/a</td></tr>')
        return (f'<tr style="background:#fafaf8;color:#6b6b76"><td>{k[:10]} {k[11:16]} UTC</td>'
                f'<td>\u2014</td><td>no snapshot recorded</td><td>\u2014</td><td>\u2014</td>'
                f'<td>\u2014</td><td>\u2014</td><td>\u2014</td><td>\u2014</td></tr>')

    items = [(r["hour_utc"], _row_html(r)) for r in rows_out]
    items += [(k, _gap_row(k)) for k in missing_hours]
    items.sort(key=lambda t: t[0])
    hist_table = (
        '<table><thead><tr><th>Hour</th><th>Cheapest (SUN)</th><th>Cheapest provider(s)</th>'
        '<th>Median (SUN)</th><th>Tronergy (SUN)</th><th>Tronergy 65k (TRX)</th><th>Row if listed</th>'
        '<th>Gap to cheapest (TRX)</th><th>0.05-TRX guarantee</th></tr></thead><tbody>\n'
        + "\n".join(html for _, html in items) + "\n</tbody></table>")
    mh = len(rows_out)
    recon = sum(1 for r in rows_out if str(r.get("reconstructed", "")).lower() == "yes")
    market_filled = sum(1 for k in missing_hours if (gap_market or {}).get(k))
    hist_summary = (
        f"<strong>{mh} hourly snapshot{'s' if mh != 1 else ''} archived</strong> since "
        f"{rows_out[0]['hour_utc'][:16].replace('T', ' ')} UTC. In that record Tronergy's own row was "
        f"the cheapest of the rows compared in <strong>{cheapest_hours} of {mh}</strong> hour"
        f"{'s' if mh != 1 else ''}. The 0.05-TRX lowest-price guarantee (we are cheapest, or no more than "
        f"0.05 TRX above the cheapest public offer) was met in <strong>{mh - exposed_hours} of {mh}</strong> "
        f"and exposed in <strong>{exposed_hours} of {mh}</strong>. "
        + (f"<strong>{len(missing_hours)} hour{'s' if len(missing_hours) != 1 else ''} in this range "
           f"{'have' if len(missing_hours) != 1 else 'has'} no snapshot</strong> "
           f"({', '.join(k[11:16] for k in missing_hours)} UTC) \u2014 the price feed did not answer or no "
           f"hourly snapshot was taken then; they are shown as \"no snapshot recorded\" "
           + (f"or, where \u2021, with the market side only, " if market_filled else "")
           + f"and nothing was estimated or filled in. "
           + "".join(f" {n['text']}. " for n in OUTAGE_NOTES
                     if any(n["start"] <= k <= n["end"] for k in missing_hours))
           + (f"\u2021 {market_filled} hour{'s' if market_filled != 1 else ''} show the market side only "
              f"(cheapest, cheapest provider, median) because our own quote is missing for them: those three "
              f"columns come from the TEnergy per-provider history for the hour, by the same rule as a live "
              f"snapshot (each provider's last 1h quote in the hour, providers reporting within 120 s of the "
              f"latest observation). The Tronergy columns are left empty \u2014 no price was carried over. "
              if market_filled else "")
           if missing_hours else "")
        + (f"\u2020 {recon} row{'s' if recon != 1 else ''} marked \u2020 "
           f"{'were' if recon != 1 else 'was'} filled in afterwards from the two public history APIs "
           f"(Tronergy price-history and the TEnergy per-provider history) for the hour in question \u2014 "
           f"recorded data, no estimate or interpolation. " if recon else "")
        + f"Gap = Tronergy 65k price minus the cheapest active board offer that hour; negative means Tronergy "
        f"was below it. Archive: <a href=\"data/compare-history.csv\">CSV</a> \u00b7 "
        f"<a href=\"data/compare-history.json\">JSON</a> (CC BY 4.0).")
    stats = {"hours": mh, "tronergy_cheapest_hours": cheapest_hours,
             "guarantee_met_hours": mh - exposed_hours,
             "guarantee_exposed_hours": exposed_hours, "guarantee_trx": GUARANTEE_TRX,
             "missing_hours": len(missing_hours), "missing_hour_utc": missing_hours,
             "market_only_hours": market_filled,
             "market_only_hour_utc": [k for k in missing_hours if (gap_market or {}).get(k)],
             "reconstructed_hours": recon}
    return hist_table, hist_summary, missing_hours, stats


def load_gap_market(site_dir):
    """Market-side figures for hours with no Tronergy snapshot (data/compare-history-gaps.json).

    Written by tools/fill_gap_market.py from the TEnergy per-provider history. Optional:
    without the file the gap rows render as before ("no snapshot recorded").
    """
    p = os.path.join(site_dir, "data", "compare-history-gaps.json")
    if not os.path.exists(p):
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            return (json.load(f).get("hours") or {})
    except Exception:  # noqa: BLE001 - a broken side file must not break the page
        return {}


def main():
    if os.environ.get("SSL_CERT_FILE") is None and os.path.exists("/etc/ssl/cert.pem"):
        ssl._create_default_https_context = ssl.create_default_context

    m = fetch(BOARD)
    rate = fetch(RATE)
    hist = fetch(HIST)

    as_of = m["as_of"][:16].replace("T", " ") + " UTC"
    providers = m["providers"]
    total = len(providers)
    active = [p for p in providers
              if not p.get("stale") and not p.get("off_for_orders")
              and p.get("price_sun_1h") is not None]
    active.sort(key=lambda p: (p["price_sun_1h"], p["name"].lower()))

    us_sun = float(rate["sunPerEnergy"])
    us_trx = float(rate["priceTrx"])

    # The hour's own quote is the authority, not the live value at snapshot time.
    # The repricer can fire mid-hour (it did at 2026-12-23 10:16Z, twelve minutes
    # after the 10:00Z quote), so a snapshot taken afterwards records a quote that is
    # not the hour's published one - audit_archive.py flags that as a mismatch
    # (10:00Z held 24.9137 SUN while price-history for 10:00Z is 24.9309).
    # price-history is one point per hour; when its bucket for this hour is a real
    # quote (basis=quote) we archive and publish that value instead.
    hour_key = m["as_of"][:13] + ":00Z"
    cur_pt = next((pt for pt in hist["points"]
                   if (pt.get("time") or "")[:13] + ":00Z" == hour_key), None)
    if cur_pt and (cur_pt.get("basis") or "quote") == "quote" \
            and abs(float(cur_pt["sunPerEnergy"]) - us_sun) > 0.005:
        print(f"hour quote: price-history {hour_key} gives {cur_pt['sunPerEnergy']} SUN "
              f"({cur_pt['priceTrx']} TRX); live /rate was {us_sun} SUN ({us_trx} TRX) - using the hour quote")
        us_sun = float(cur_pt["sunPerEnergy"])
        us_trx = float(cur_pt["priceTrx"])

    rows = []
    for p in active:
        sun = float(p["price_sun_1h"])
        day = None
        if p.get("price_sun_1d") is not None:
            day = two_dp(round(trx_65k(float(p['price_sun_1d'])), 6))
        rows.append({"name": p["name"], "sun": sun, "trx": trx_65k(sun), "day": day,
                     "access": ",".join(p.get("kinds") or []) or "—", "is_us": False})
    rows.append({"name": "Tronergy", "sun": us_sun, "trx": us_trx, "day": None,
                 "access": "api", "is_us": True})
    rows.sort(key=lambda r: (r["sun"], r["name"].lower()))

    pos = [i for i, r in enumerate(rows, 1) if r["is_us"]][0]
    above = sum(1 for r in rows if r["sun"] < us_sun)  # strictly cheaper rows (= board rows cheaper than us)
    tied = above == 0 and abs(us_sun - min(r["sun"] for r in rows if not r["is_us"])) < 1e-9
    board = [r for r in rows if not r["is_us"]]
    cheapest = board[0]
    cheapest_names = [r["name"] for r in board if r["sun"] == cheapest["sun"]]
    # second distinct board price, for the "followed by ..." clause
    second = None
    for r in board:
        if r["sun"] > cheapest["sun"]:
            second = r
            break
    suns = sorted(r["sun"] for r in rows if not r["is_us"])
    n = len(suns)
    mean_sun = sum(suns) / n
    med_sun = suns[n // 2] if n % 2 else (suns[n // 2 - 1] + suns[n // 2]) / 2
    max_sun = suns[-1]
    gap = us_trx - trx_65k(cheapest["sun"])

    # 168h own-price history, hour-of-day averages
    # "carried" points repeat the previous quote (no new quote that hour, e.g. during an
    # outage) and are not observations - hour-of-day averages and the range use quotes only.
    pts = [p for p in hist["points"] if (p.get("basis") or "quote") == "quote"] \
        or hist["points"]
    byh = {}
    for p in pts:
        byh.setdefault(int(p["time"][11:13]), []).append(float(p["priceTrx"]))
    havg = {h: sum(v) / len(v) for h, v in byh.items()}
    hmax = max(havg, key=havg.get)
    # cheapest contiguous 2-hour window (wrap allowed) over the hour-of-day averages
    wins = {}
    for h in havg:
        vals = [havg.get((h + k) % 24) for k in (0, 1)]
        if all(v is not None for v in vals):
            wins[h] = sum(vals) / 2
    hmin = min(wins, key=wins.get)
    win_avg = wins[hmin]
    lo, hi = min(p["priceTrx"] for p in pts), max(p["priceTrx"] for p in pts)
    hist_to = hist["window"]["to"][:16].replace("T", " ") + " UTC"

    # table
    trs = []
    for i, r in enumerate(rows, 1):
        day = r["day"] if r["day"] else "—"
        if r["is_us"]:
            trs.append(f'<tr style="background:#fff4ec;font-weight:600"><td>{i}</td><td>Tronergy '
                       f'<span class="muted">(this site — not on the board; price from Tronergy public API)</span></td>'
                       f'<td>{sun_str(r["sun"])}</td><td>{r["trx"]:.4f}</td><td>—</td><td>{r["access"]}</td></tr>')
        else:
            trs.append(f'<tr><td>{i}</td><td>{r["name"]}</td><td>{sun_str(r["sun"])}</td>'
                       f'<td>{r["trx"]:.4f}</td><td>{day}</td><td>{r["access"]}</td></tr>')
    table = "\n".join(trs)

    cheapest_txt = (" and ".join(cheapest_names) if len(cheapest_names) <= 2
                    else ", ".join(cheapest_names[:-1]) + " and " + cheapest_names[-1])
    second_clause = ""
    if second is not None:
        second_clause = (f", followed by {second['name']} at {second['trx']:.4f} TRX "
                         f"({sun_str(second['sun'])} SUN)")
    if tied:
        reading = (f"<strong>Tronergy ties for the cheapest of the {n + 1} rows</strong> at this hour: "
                   f"{us_trx:.4f} TRX ({sun_str(us_sun)} SUN), level with the cheapest board offer "
                   f"({cheapest['name']} at {sun_str(cheapest['sun'])} SUN).")
    elif above == 0:
        reading = (f"<strong>Tronergy is the cheapest of the {n + 1} rows</strong> at this hour: "
                   f"{us_trx:.4f} TRX ({sun_str(us_sun)} SUN); the cheapest board provider is "
                   f"{cheapest['name']} at {cheapest['trx']:.4f} TRX ({sun_str(cheapest['sun'])} SUN).")
    else:
        reading = (f"cheapest is <strong>{trx_65k(cheapest['sun']):.3f} TRX</strong> "
                   f"({sun_str(cheapest['sun'])} SUN, {cheapest_txt}){second_clause}; "
                   f"<strong>Tronergy {us_trx:.4f} TRX ranks {ordinal(pos)} of the {n + 1} rows</strong>, "
                   f"{gap:.4f} TRX above the cheapest ({above} cheaper).")
    reading += (f" Median of the {n} board providers {trx_65k(med_sun):.2f} TRX, average "
                f"{trx_65k(mean_sun):.2f} TRX, most expensive active provider {trx_65k(max_sun):.3f} TRX "
                f"({sun_str(max_sun)} SUN).")

    spread_all = (trx_65k(max_sun) - trx_65k(cheapest["sun"])) * 1000
    spread_med = (trx_65k(med_sun) - trx_65k(cheapest["sun"])) * 1000

    if tied:
        rank_txt = f"level with the cheapest board offer (would rank joint 1st of {n + 1} rows)"
    elif above == 0:
        rank_txt = f"which would rank 1st of {n + 1} rows"
    else:
        rank_txt = f"which would rank {ordinal(pos)} of {n + 1} rows"
    q1 = (f"In the snapshot of {as_of} from the public TEnergy market API, {n} of {total} tracked providers "
          f"were active and taking orders. The cheapest 1-hour price for 65,000 energy among them was "
          f"{sun_str(cheapest['sun'])} SUN = {trx_65k(cheapest['sun']):.3f} TRX, offered by "
          f"{' and '.join(cheapest_names) if len(cheapest_names) == 2 else ', '.join(cheapest_names)}"
          + (f", followed by {second['name']} at {sun_str(second['sun'])} SUN ({second['trx']:.4f} TRX)" if second else "")
          + f". Tronergy's own public quote at the same time was {sun_str(us_sun)} SUN ({us_trx:.4f} TRX), "
            f"{rank_txt}. Prices change hourly.")
    q2 = (f"A provider quoting X SUN per energy unit charges X x 65,000 / 1,000,000 TRX for 65,000 energy. "
          f"At the {as_of} snapshot the range across the {n} active board providers was "
          f"{trx_65k(cheapest['sun']):.3f} TRX ({sun_str(cheapest['sun'])} SUN) to {trx_65k(max_sun):.3f} TRX "
          f"({sun_str(max_sun)} SUN), median {trx_65k(med_sun):.2f} TRX. Tronergy's own public price at the same "
          f"time was {us_trx:.4f} TRX ({sun_str(us_sun)} SUN).")
    q3 = (f"Energy rental prices follow demand and move hourly. Over the 168 hours to {hist_to}, Tronergy's public "
          f"price-history ranged from {lo} TRX to {hi} TRX per 65,000 energy; the 7-day average for the 2-hour "
          f"window {hmin:02d}:00-{(hmin + 2) % 24:02d}:00 UTC was {win_avg:.4f} TRX and at {hmax:02d}:00 UTC "
          f"{havg[hmax]:.4f} TRX. Batch payouts can be scheduled into the cheap window.")

    # ---- hourly archive: loaded before rendering so the page shows the series ----
    import csv
    data_dir = os.path.join(os.path.dirname(os.path.abspath(OUT)), "data")
    os.makedirs(data_dir, exist_ok=True)
    hist_csv = os.path.join(data_dir, "compare-history.csv")
    hist_json = os.path.join(data_dir, "compare-history.json")
    fields = ["hour_utc", "snapshot_as_of", "board_total", "board_active", "cheapest_sun",
              "cheapest_providers", "median_sun", "mean_sun", "max_sun", "tronergy_sun",
              "tronergy_trx_65k", "rank_if_listed", "rows_compared", "cheaper_providers",
              "gap_to_cheapest_trx", "tied_for_cheapest", "reconstructed"]
    row = {
        "hour_utc": m["as_of"][:13] + ":00Z",
        "snapshot_as_of": m["as_of"], "board_total": total, "board_active": n,
        "cheapest_sun": sun_str(cheapest["sun"]), "cheapest_providers": "; ".join(cheapest_names),
        "median_sun": sun_str(med_sun), "mean_sun": f"{mean_sun:.4f}", "max_sun": sun_str(max_sun),
        "tronergy_sun": sun_str(us_sun), "tronergy_trx_65k": f"{us_trx:.4f}",
        "rank_if_listed": pos, "rows_compared": n + 1, "cheaper_providers": above,
        "gap_to_cheapest_trx": f"{gap:.4f}", "tied_for_cheapest": "yes" if tied else "no",
    }
    rows_out = []
    if os.path.exists(hist_csv):
        with open(hist_csv, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r.get("hour_utc") and r["hour_utc"] != row["hour_utc"]:
                    rows_out.append(r)
    rows_out.append(row)
    rows_out.sort(key=lambda r: r["hour_utc"])

    hist_table, hist_summary, missing_hours, _stats = archive_block(
        rows_out, gap_market=load_gap_market(os.path.dirname(os.path.abspath(OUT))))
    html = TEMPLATE
    for k, v in {
        "{{SNAP}}": as_of, "{{N}}": str(n), "{{TOTAL}}": str(total), "{{EXCL}}": str(total - n),
        "{{DESC_MIN}}": f"{trx_65k(cheapest['sun']):.3f}", "{{MED}}": f"{trx_65k(med_sun):.2f}",
        "{{US}}": f"{us_trx:.4f}", "{{POS}}": str(pos), "{{ROWS}}": str(n + 1),
        "{{Q1}}": q1, "{{Q2}}": q2, "{{Q3}}": q3,
        "{{READING}}": reading, "{{TABLE}}": table,
        "{{HI}}": str(hi), "{{LO}}": str(lo), "{{HIST_TO}}": hist_to,
        "{{WIN}}": f"{hmin:02d}:00-{(hmin + 2) % 24:02d}:00", "{{WINAVG}}": f"{win_avg:.4f}",
        "{{HMAX}}": f"{hmax:02d}:00", "{{HMAXAVG}}": f"{havg[hmax]:.4f}",
        "{{SPREAD_ALL}}": f"{spread_all:,.0f}", "{{SPREAD_MED}}": f"{spread_med:,.0f}",
        "{{HIST_SUMMARY}}": hist_summary, "{{HIST_TABLE}}": hist_table,
    }.items():
        html = html.replace(k, v)
    assert "{{" not in html, "unreplaced token"

    with open(OUT, "w", encoding="utf-8") as f:
        f.write(html)

    # Machine-readable twin of the table (same inputs, same run) for directories and agents.
    snap = {
        "generated_from": {"board": BOARD, "rate": RATE, "history": HIST},
        "publisher": "Tronergy (tronergy.io) — affiliation disclosed",
        "as_of": m["as_of"], "energy": 65000, "term": "1h",
        "board_providers_total": total, "board_providers_active": n,
        "board_excluded_stale_or_off": total - n,
        "cheapest": {"sun": cheapest["sun"], "trx_65k": round(trx_65k(cheapest["sun"]), 6),
                     "providers": cheapest_names},
        "second_cheapest": ({"name": second["name"], "sun": second["sun"],
                             "trx_65k": round(trx_65k(second["sun"]), 6)} if second else None),
        "median_sun": round(med_sun, 4), "median_trx_65k": round(trx_65k(med_sun), 6),
        "mean_sun": round(mean_sun, 4), "mean_trx_65k": round(trx_65k(mean_sun), 6),
        "max": {"sun": round(max_sun, 4), "trx_65k": round(trx_65k(max_sun), 6)},
        "tronergy": {"listed_on_tenergy_board": False, "sun": us_sun, "trx_65k": us_trx,
                     "quoted_at": rate.get("quotedAt"), "rank_if_listed": pos,
                     "rows_compared": n + 1, "cheaper_providers": above,
                     "gap_to_cheapest_trx": round(gap, 6), "tied_for_cheapest": bool(tied)},
        "history_168h": {"window_to": hist["window"]["to"], "min_trx": lo, "max_trx": hi,
                         "cheapest_2h_utc": f"{hmin:02d}:00-{(hmin + 2) % 24:02d}:00",
                         "cheapest_2h_avg_trx": round(win_avg, 4),
                         "dearest_hour_utc": f"{hmax:02d}:00",
                         "dearest_hour_avg_trx": round(havg[hmax], 4)},
        "rows": [{"rank": i, "provider": ("Tronergy" if r["is_us"] else r["name"]),
                  "sun": r["sun"], "trx_65k": round(r["trx"], 6),
                  "trx_65k_1d": (float(r["day"]) if r["day"] else None),
                  "access": r["access"], "is_publisher": r["is_us"]}
                 for i, r in enumerate(rows, 1)],
        "licence": "CC BY 4.0 — credit \"Tronergy, tronergy.io\"",
        "note": "Timestamped snapshot, not a quote. Prices are market-based and change hourly.",
    }
    data_dir = os.path.join(os.path.dirname(os.path.abspath(OUT)), "data")
    os.makedirs(data_dir, exist_ok=True)
    JSON_OUT = os.path.join(data_dir, "compare-snapshot.json")
    with open(JSON_OUT, "w", encoding="utf-8") as f:
        json.dump(snap, f, indent=2, ensure_ascii=False)
        f.write("\n")
    # Time series: rows_out (rebuilt above) is written here, one row per UTC hour.
    if True:
        with open(hist_csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
            w.writeheader()
            for r in rows_out:
                w.writerow({k: r.get(k, "") for k in fields})
        with open(hist_json, "w", encoding="utf-8") as f:
            json.dump({"description": "Hourly archive of the 65k/1h TRON energy price comparison snapshot "
                                     "(TEnergy board + Tronergy public rate). One row per UTC hour, "
                                     "upserted on each refresh.",
                       "licence": "CC BY 4.0 — credit \"Tronergy, tronergy.io\"",
                       "generated_from": snap["generated_from"], "hours": len(rows_out),
                       "summary": _stats,
                       "rows": rows_out}, f, indent=2, ensure_ascii=False)
            f.write("\n")
    print(f"wrote {hist_csv} ({len(rows_out)} hours) and {hist_json}")

    print(f"wrote {JSON_OUT} ({os.path.getsize(JSON_OUT)} B)")
    print(f"wrote {OUT} ({len(html)} B) snapshot {as_of}: {n} active of {total}; cheapest "
          f"{sun_str(cheapest['sun'])} SUN; Tronergy {us_sun} SUN rank {pos}/{n + 1}")


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>TRON Energy Price Comparison — 65,000 Energy for 1 Hour (Live Snapshot)</title>
<meta name="description" content="Compare TRON energy rental prices for 65,000 energy (1 hour) across {{N}} active board providers. Snapshot {{SNAP}} plus the live Tronergy price. Cheapest at this hour {{DESC_MIN}} TRX; median {{MED}} TRX.">
<link rel="canonical" href="https://deuxego.github.io/tronergy-energy-price/compare.html">
<link rel="sitemap" type="application/xml" href="https://deuxego.github.io/tronergy-energy-price/sitemap.xml">
<meta property="og:title" content="TRON Energy Price Comparison — 65,000 Energy, 1 Hour">
<meta property="og:description" content="{{N}} active providers compared at {{SNAP}}: cheapest {{DESC_MIN}} TRX, median {{MED}} TRX, Tronergy {{US}} TRX.">
<meta property="og:type" content="article">
<style>
:root{--bg:#fafaf8;--fg:#141416;--muted:#6b6b76;--line:#e6e6ea;--accent:#ff6a1a;--card:#fff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,sans-serif}
.wrap{max-width:860px;margin:0 auto;padding:36px 20px 60px}
h1{font-size:34px;line-height:1.15;margin:0 0 10px}h2{font-size:20px;margin:34px 0 10px}h3{font-size:16px;margin:20px 0 6px}
p{margin:0 0 14px}.muted{color:var(--muted);font-size:14px}
table{border-collapse:collapse;width:100%;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden;font-size:15px}
th,td{padding:9px 12px;text-align:left;border-bottom:1px solid var(--line)}th{background:#f4f4f1;font-size:13px;color:var(--muted);font-weight:600}
tr:last-child td{border-bottom:0}
a{color:var(--accent)}.cta{display:inline-block;margin-top:8px;background:var(--fg);color:#fff;padding:11px 16px;border-radius:10px;text-decoration:none;font-weight:600}
.box{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px}
code{background:#f1f1ee;padding:1px 5px;border-radius:4px;font-size:14px}
footer{margin-top:46px;border-top:1px solid var(--line);padding-top:16px;color:var(--muted);font-size:13px}
@media(max-width:560px){h1{font-size:28px}}
</style>
<script type="application/ld+json">
{"@context":"https://schema.org","@type":"FAQPage","mainEntity":[
{"@type":"Question","name":"Which TRON energy provider is cheapest for 65,000 energy for 1 hour?","acceptedAnswer":{"@type":"Answer","text":"{{Q1}}"}},
{"@type":"Question","name":"How much does 65,000 TRON energy cost?","acceptedAnswer":{"@type":"Answer","text":"{{Q2}}"}},
{"@type":"Question","name":"Why is TRON energy cheaper at some hours than others?","acceptedAnswer":{"@type":"Answer","text":"{{Q3}}"}},
{"@type":"Question","name":"Is Tronergy listed on the TEnergy price board?","acceptedAnswer":{"@type":"Answer","text":"No. Tronergy is not listed on the TEnergy board or on other comparison boards as of {{SNAP}}. Its price in this table is read from its own public, keyless price API (apiv2.tronergy.io) and is disclosed as the publisher's own product."}}
]}
</script>
</head>
<body>
<div class="wrap">
<p class="muted">Affiliation disclosed: this page is published by Tronergy. Data for other providers comes from the public TEnergy market API; Tronergy's own price comes from its public price API. Snapshot taken {{SNAP}}. Regenerated from those two endpoints at every refresh; the table is a timestamped snapshot, not a quote.</p>
<h1>TRON Energy Price Comparison — 65,000 Energy for 1 Hour</h1>
<p>What 65,000 energy (one USDT-TRC20 transfer to an address that already holds USDT, 1-hour rental) costs at every provider that was active and taking orders at <strong>{{SNAP}}</strong>. {{N}} of the {{TOTAL}} providers tracked by the TEnergy board were live at that moment; the other {{EXCL}} were stale or not taking orders and are excluded.</p>

<div class="box">
<strong>Reading of the snapshot:</strong> {{READING}} <span class="muted">Tronergy's live price now: <span id="live">loading…</span></span>
</div>

<h2>Comparison table — 1-hour rental, 65,000 energy</h2>
<p class="muted">Sorted by price, {{ROWS}} rows. # is row position in this table; Tronergy's row is inserted from its own API and is not on the board. SUN = sun per energy unit (1 SUN = 0.001 TRX per energy). 24h column is the provider's 1-day rental price for 65,000 energy, where it quoted one.</p>
<table>
<thead><tr><th>#</th><th>Provider</th><th>SUN</th><th>65k / 1h (TRX)</th><th>65k / 1d (TRX)</th><th>Access</th></tr></thead>
<tbody>
{{TABLE}}
</tbody>
</table>
<p class="muted">Snapshot {{SNAP}}. Sources: <code>api.tenergy.me/v1/market</code> (all providers except Tronergy) and <code>apiv2.tronergy.io/api/relayer_tron/public/rate?energy=65000</code> (Tronergy). TEnergy's API includes its own routed/fee rules; prices shown are the board's quoted 1h prices. Verify with the two public endpoints before relying on any figure.</p>

<h2>What the range means</h2>
<p>For 1,000 transfers per month (65,000 energy each) the difference between the cheapest active offer and the most expensive is <strong>{{SPREAD_ALL}} TRX per month</strong>; between the median and the cheapest it is {{SPREAD_MED}} TRX. That spread is why comparing at the hour you actually send matters — and why the price moves: over the 7 days to {{HIST_TO}} Tronergy's price ranged {{LO}}–{{HI}} TRX, averaging {{WINAVG}} TRX in the {{WIN}} UTC window versus {{HMAXAVG}} TRX at {{HMAX}} UTC.</p>
<p>See <a href="cheapest-time.html">when TRON energy is cheapest (hour-by-hour)</a> for the full schedule and <a href="usdt-trc20-fees-at-volume.html">USDT TRC-20 fees at volume</a> for larger batches.</p>

<h2>Archived hourly snapshots</h2>
<p>{{HIST_SUMMARY}}</p>
{{HIST_TABLE}}
<p class="muted">One row per UTC hour, written by the same script that renders this page; each refresh replaces the current hour and keeps earlier hours.</p>

<h2>How to verify this table yourself</h2>
<p>Both inputs are public and need no API key:</p>
<p><code>curl -s https://apiv2.tronergy.io/api/relayer_tron/public/rate?energy=65000</code><br>
<code>curl -s https://api.tenergy.me/v1/market</code></p>
<p>Tronergy's hourly history: <code>https://apiv2.tronergy.io/api/relayer_tron/public/price-history?hours=168&amp;energy=65000</code>. A 7-day hourly dataset is also published at <a href="data.html">data.html</a> (CSV/JSON, CC BY 4.0). This exact table is also available as machine-readable JSON: <a href="data/compare-snapshot.json">data/compare-snapshot.json</a> (regenerated from the same two endpoints in the same run). Every refresh also appends one row per UTC hour to the growing archive: <a href="data/compare-history.csv">data/compare-history.csv</a> / <a href="data/compare-history.json">.json</a> (cheapest, median, Tronergy rank and gap per hour; CC BY 4.0).</p>

<h2>Related</h2>
<p><a href="./">TRON energy price today — live price + savings calculator</a> · <a href="cheapest-time.html">When is TRON energy cheapest?</a> · <a href="usdt-trc20-fees-at-volume.html">USDT TRC-20 fees at volume</a> · <a href="gasless-trc20-api.html">Send USDT without TRX (gasless API)</a> · <a href="price-api.html">Price API (free, no key)</a> · <a href="data.html">Hourly price dataset</a> · <a href="market-by-hour.html">Market-wide price by hour (7 days)</a> · <a href="uptime.html">API uptime record</a></p>
<a class="cta" href="https://tronergy.io/price">See Tronergy's live price page →</a>

<footer>
  Published by Tronergy (affiliation disclosed). Comparison snapshot computed {{SNAP}} from the public TEnergy market API ({{TOTAL}} providers, {{N}} active) and Tronergy's public rate API. Prices are market-based and change hourly; this page is a timestamped snapshot, not a quote. Tronergy is not listed on the TEnergy board; its row is shown for comparison from its own API.
  <br><a href="https://tronergy.io">tronergy.io</a> · <a href="https://docs.tronergy.io">docs.tronergy.io</a>
</footer>
</div>
<script>
(async()=>{
  try{
    const r=await fetch('https://apiv2.tronergy.io/api/relayer_tron/public/rate?energy=65000').then(r=>r.json());
    document.getElementById('live').textContent=r.priceTrx+' TRX ('+r.sunPerEnergy+' SUN) at '+r.quotedAt;
  }catch(e){ document.getElementById('live').textContent='see public API'; }
})();
</script>
</body>
</html>
"""

def refresh_archive_offline():
    """Re-render ONLY the archived-snapshots block of compare.html from the CSV.

    No network: used while the price API is unreachable so the archive can still
    show the hours that could not be recorded. Idempotent.
    """
    import csv as _csv
    site = os.path.dirname(os.path.abspath(OUT))
    hist_csv = os.path.join(site, "data", "compare-history.csv")
    hist_json = os.path.join(site, "data", "compare-history.json")
    with open(hist_csv, newline="", encoding="utf-8") as f:
        rows_out = [r for r in _csv.DictReader(f) if r.get("hour_utc")]
    rows_out.sort(key=lambda r: r["hour_utc"])
    if not rows_out:
        raise SystemExit("archive CSV is empty")
    hist_table, hist_summary, missing, stats = archive_block(rows_out, gap_market=load_gap_market(site))
    html = open(OUT, encoding="utf-8").read()
    pat = re.compile(r"(<h2>Archived hourly snapshots</h2>\n<p>)(.*?)(</p>\n)(.*?)(\n<p class=\"muted\">One row per UTC hour)", re.S)
    if not pat.search(html):
        raise SystemExit("archive section not found in " + OUT)
    html = pat.sub(lambda m: m.group(1) + hist_summary + m.group(3) + hist_table + m.group(5), html, count=1)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(html)
    if os.path.exists(hist_json):
        with open(hist_json, encoding="utf-8") as f:
            j = json.load(f)
        j["hours"] = stats["hours"]
        j["summary"] = stats
        j["rows"] = rows_out
        with open(hist_json, "w", encoding="utf-8") as f:
            json.dump(j, f, indent=2, ensure_ascii=False)
            f.write("\n")
    print(f"refreshed archive block: {stats['hours']} hours, {len(missing)} missing, "
          f"{stats['tronergy_cheapest_hours']} cheapest, {stats['guarantee_exposed_hours']} exposed")
    return stats


if __name__ == "__main__":
    if "--refresh-archive" in sys.argv[1:]:
        refresh_archive_offline()
    else:
        main()
