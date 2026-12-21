#!/usr/bin/env python3
"""Fill gap hours in data/compare-history.csv from the two public history APIs.

While apiv2.tronergy.io was down (from 2026-12-20 18:13Z) no hourly comparison
snapshot could be taken, so those hours show as "no snapshot recorded". Both
inputs keep their own history, so the missing hours can be reconstructed later
from recorded data only - never estimated:

  Tronergy price for hour H : apiv2 .../public/price-history?hours=168&energy=65000
  Board prices for hour H   : api.tenergy.me/v1/market/history?hours=168&slug=<slug>
                              (same method as reports/price-guarantee-exposure-*.md:
                               each provider's last 1h quote inside hour H; the
                               observation minute = the latest one in that hour)

Rows written this way are flagged reconstructed=yes in the CSV/JSON so the page
can label them. If the price-history API is unreachable the tool writes nothing
and exits 3.

Usage:
  python3 tools/backfill_compare_history.py --dry-run
  python3 tools/backfill_compare_history.py            # writes missing hours
  python3 tools/backfill_compare_history.py --price-history-file fixture.json --site-dir /tmp/copy
"""
import argparse, csv, json, os, re, ssl, sys, urllib.request
from datetime import datetime, timedelta, timezone

UA = "Mozilla/5.0 (compatible; tronergy-growth-bot/1.0)"
BOARD = "https://api.tenergy.me/v1/market"
HIST = "https://api.tenergy.me/v1/market/history?hours={h}&slug={slug}"
PRICE_HIST = "https://apiv2.tronergy.io/api/relayer_tron/public/price-history?hours={h}&energy=65000"
FIELDS = ["hour_utc", "snapshot_as_of", "board_total", "board_active", "cheapest_sun",
          "cheapest_providers", "median_sun", "mean_sun", "max_sun", "tronergy_sun",
          "tronergy_trx_65k", "rank_if_listed", "rows_compared", "cheaper_providers",
          "gap_to_cheapest_trx", "tied_for_cheapest", "reconstructed"]

_here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(_here, "..", "content", "site")):
    ROOT = os.path.dirname(_here); DEFAULT_SITE = os.path.join(ROOT, "content", "site")
else:
    DEFAULT_SITE = os.path.dirname(_here)


def _ssl_context():
    """python.org builds on macOS ship no default CA bundle: certifi, then system bundle."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        pass
    for cafile in ("/etc/ssl/cert.pem", "/usr/local/etc/openssl/cert.pem"):
        if os.path.exists(cafile):
            return ssl.create_default_context(cafile=cafile)
    return ssl.create_default_context()


SSL_CTX = _ssl_context()


def fetch(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
        return json.loads(r.read().decode("utf-8"))


def sun_str(v):
    return f"{v:.4f}".rstrip("0").rstrip(".")


def trx_65k(sun):
    return sun * 65000 / 1_000_000


def hour_of(ts):
    """UTC hour key 'YYYY-MM-DDTHH' from an ISO timestamp (Z, offset or naive)."""
    d = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H")


def hour_key(h):
    return datetime.strptime(h[:13], "%Y-%m-%dT%H").replace(tzinfo=timezone.utc)


def missing_hours(rows, now=None):
    """UTC hours from the first archived row through the last fully-elapsed hour with no row."""
    if not rows:
        return []
    now = now or datetime.now(timezone.utc)
    last_full = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
    start = hour_key(rows[0]["hour_utc"])
    end = max(hour_key(rows[-1]["hour_utc"]), last_full)
    have = {r["hour_utc"] for r in rows if r.get("tronergy_sun")}
    out, cur = [], start
    while cur <= end:
        k = cur.strftime("%Y-%m-%dT%H:00Z")
        if k not in have:
            out.append(k)
        cur += timedelta(hours=1)
    return out


PRICE_HISTORY_MAX_HOURS = 168  # documented limit: 1..168 (docs.tronergy.io /docs/api/pricing#price-history)


def us_prices_from_history(price_hist):
    """{'YYYY-MM-DDTHH': (sun, trx, basis)} from a price-history response.

    `basis` is part of the documented payload and decides whether a point is our
    quote for that hour: 'quote' = the price we quoted, 'carried' = no new price
    that hour (the previous price repeated), 'sale' = average sale price (only
    used for hours before quotes were recorded). Only 'quote' can stand in for
    the hourly snapshot - carried/sale are not a quote for that hour.
    """
    out = {}
    for p in price_hist.get("points", []):
        try:
            trx = float(p["priceTrx"])
        except (KeyError, TypeError, ValueError):
            continue
        sun = p.get("sunPerEnergy")
        sun = float(sun) if sun is not None else round(trx / 65000 * 1_000_000, 4)
        basis = p.get("basis") or "quote"  # older fixtures without the field
        out[hour_of(p["time"])] = (sun, trx, basis)
    return out


def not_quote_reason(hour, our, window_start=None):
    """Why a gap hour cannot be used as a Tronergy quote, or None if it can."""
    hk = hour[:13]
    if hk not in our:
        # A missing hour is either inside the returned window (the API has no
        # point for it) or older than it (the 168 h retention rolled it off and
        # it can never be recovered from this endpoint).
        if window_start is not None and hour_key(hour) < window_start:
            return f"older than the {PRICE_HISTORY_MAX_HOURS}h price-history window (rolled off)"
        return "no price recorded"
    basis = our[hk][2]
    if basis != "quote":
        return f"basis={basis}"
    return None


def reconstruct_hour(hour, histories, our, n_providers):
    """Build one archive row from recorded board + our-price history.

    histories: {slug: (name, [points])}. Each provider contributes its last
    observation inside `hour`; the observation minute is the latest such ts and
    only providers reporting within 120 s of it count as active, mirroring the
    live rule (stale/off rows excluded). Returns None if nothing is recorded.
    """
    hk = hour[:13]
    if hk not in our or our[hk][2] != "quote":
        return None
    obs = {}
    for slug, (name, pts) in histories.items():
        last = None
        for p in pts:
            if p.get("ts", "")[:13] != hk or p.get("price_sun_1h") is None:
                continue
            if last is None or p["ts"] > last["ts"]:
                last = p
        if last:
            obs[slug] = (name, float(last["price_sun_1h"]), last["ts"])
    if not obs:
        return None
    ref = max(v[2] for v in obs.values())
    ref_dt = datetime.fromisoformat(ref.replace("Z", "+00:00"))
    active = []
    for slug, (name, sun, ts) in obs.items():
        d = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if abs((ref_dt - d).total_seconds()) <= 120:
            active.append({"name": name, "sun": sun})
    if not active:
        return None
    active.sort(key=lambda r: (r["sun"], r["name"].lower()))
    suns = sorted(r["sun"] for r in active)
    n = len(suns)
    mean_sun = sum(suns) / n
    med_sun = suns[n // 2] if n % 2 else (suns[n // 2 - 1] + suns[n // 2]) / 2
    cheapest = suns[0]
    cheapest_names = [r["name"] for r in active if r["sun"] == cheapest]
    us_sun, us_trx, _basis = our[hk]
    above = sum(1 for s in suns if s < us_sun)
    tied = above == 0 and abs(us_sun - cheapest) < 1e-9
    gap = us_trx - trx_65k(cheapest)
    return {
        "hour_utc": hour, "snapshot_as_of": ref, "board_total": n_providers,
        "board_active": n, "cheapest_sun": sun_str(cheapest),
        "cheapest_providers": "; ".join(cheapest_names), "median_sun": sun_str(med_sun),
        "mean_sun": f"{mean_sun:.4f}", "max_sun": sun_str(suns[-1]),
        "tronergy_sun": sun_str(us_sun), "tronergy_trx_65k": f"{us_trx:.4f}",
        "rank_if_listed": above + 1, "rows_compared": n + 1, "cheaper_providers": above,
        "gap_to_cheapest_trx": f"{gap:.4f}", "tied_for_cheapest": "yes" if tied else "no",
        "reconstructed": "yes",
    }


def read_rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if r.get("hour_utc")]


def write_rows(path, rows, fields=FIELDS):
    rows = sorted(rows, key=lambda r: r["hour_utc"])
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})


def build(site_dir, hours=168, price_hist_file=None, universe="live", log=print):
    csv_path = os.path.join(site_dir, "data", "compare-history.csv")
    rows = read_rows(csv_path)
    gaps = missing_hours(rows)
    if not gaps:
        log("no gap hours in the archive - nothing to backfill")
        return rows, []
    log(f"archive has {len(rows)} rows; {len(gaps)} hours missing: {', '.join(g[:16] for g in gaps)}")

    if price_hist_file:
        with open(price_hist_file, encoding="utf-8") as f:
            ph = json.load(f)
    else:
        try:
            ph = fetch(PRICE_HIST.format(h=hours))
        except Exception as e:  # noqa: BLE001
            log(f"Tronergy price-history unreachable ({e}) - nothing written; gaps stay marked")
            raise SystemExit(3)
    our = us_prices_from_history(ph)
    mix = {}
    for _h, (_sun, _trx, b) in our.items():
        mix[b] = mix.get(b, 0) + 1
    log(f"price-history: {len(our)} hourly points ({', '.join(f'{k}={v}' for k, v in sorted(mix.items()))}), "
        f"window {ph.get('window', {}).get('from', '?')} .. {ph.get('window', {}).get('to', '?')}")
    # price-history is capped at 168 h, so a gap hour is only recoverable until it
    # rolls out of that window; the board history keeps >=720 h and is not the limit.
    first = hour_key(gaps[0])
    deadline = first + timedelta(hours=PRICE_HISTORY_MAX_HOURS)
    win_start = None
    if isinstance(ph.get("window"), dict) and ph["window"].get("from"):
        win_start = datetime.fromisoformat(ph["window"]["from"].replace("Z", "+00:00")).astimezone(timezone.utc)
    log(f"retention: earliest gap {gaps[0]} leaves the {PRICE_HISTORY_MAX_HOURS}h price-history window after "
        f"{deadline.strftime('%Y-%m-%d %H:%MZ')} - backfill before then or that hour is unrecoverable")
    if win_start is not None:
        gone = [g for g in gaps if hour_key(g) < win_start]
        log(f"price-history window starts {win_start.strftime('%Y-%m-%d %H:%MZ')}; "
            + (f"{len(gone)} gap hour(s) already older than it and unrecoverable: {', '.join(g[:16] for g in gone)}"
               if gone else "all gap hours are inside it"))

    board = fetch(BOARD)
    providers = board.get("providers", [])
    log(f"board: {len(providers)} providers at {board.get('as_of')}, "
        f"{sum(1 for p in providers if not p.get('stale') and not p.get('off_for_orders') and p.get('price_sun_1h') is not None)} active now"
        f" (universe={universe})")

    # Same universe as a live snapshot: providers active and taking orders on the
    # board now (the history endpoint carries no stale/off flag, so today's flags are
    # the only honest filter; the caveat is stated in the output). --universe all
    # uses every provider that reported data in the hour.
    live_active = {p["slug"] for p in providers
                   if not p.get("stale") and not p.get("off_for_orders")
                   and p.get("price_sun_1h") is not None}
    histories, failed = {}, []
    for p in providers:
        slug = p.get("slug")
        if not slug:
            continue
        if universe == "live" and slug not in live_active:
            continue
        try:
            h = fetch(HIST.format(h=hours, slug=slug))
        except Exception as e:  # noqa: BLE001
            failed.append(slug)
            continue
        pts = h.get("points") or []
        if pts:
            histories[slug] = (p.get("name") or slug, pts)
    log(f"board history: {len(histories)} providers with data, {len(failed)} failed"
        + (f" ({', '.join(failed)})" if failed else ""))

    new_rows = []
    for g in gaps:
        r = reconstruct_hour(g, histories, our, len(providers))
        if r:
            new_rows.append(r)
    written = {r["hour_utc"] for r in new_rows}
    skipped = [g for g in gaps if g not in written]
    if skipped:
        reasons = {}
        for g in skipped:
            why = not_quote_reason(g, our, win_start) or "board history has no observation for that hour"
            reasons.setdefault(why, []).append(g[:16])
        for why, hrs in reasons.items():
            log(f"not reconstructable - {why}: {', '.join(hrs)}")
    for r in new_rows:
        log(f"  {r['hour_utc']}  cheapest {r['cheapest_sun']} SUN ({r['cheapest_providers']})  "
            f"ours {r['tronergy_sun']} SUN / {r['tronergy_trx_65k']} TRX  rank {r['rank_if_listed']}/"
            f"{r['rows_compared']}  gap {r['gap_to_cheapest_trx']}")
    return rows, new_rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site-dir", default=DEFAULT_SITE)
    ap.add_argument("--hours", type=int, default=168)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--price-history-file", default=None, help="offline test fixture (price-history JSON)")
    ap.add_argument("--universe", choices=["live", "all"], default="live",
                    help="providers compared: those active on the board now (default) or all that reported")
    a = ap.parse_args()
    rows, new_rows = build(a.site_dir, a.hours, a.price_history_file, a.universe)
    if not new_rows:
        print("nothing written")
        return
    if a.dry_run:
        print(f"dry run: would add {len(new_rows)} reconstructed rows (flagged reconstructed=yes)")
        return
    existing = {r["hour_utc"] for r in rows}
    merged = [r for r in rows if r["hour_utc"] not in {n["hour_utc"] for n in new_rows}] + new_rows
    for r in merged:
        r.setdefault("reconstructed", "")
    write_rows(os.path.join(a.site_dir, "data", "compare-history.csv"), merged)
    print(f"wrote {len(merged)} rows ({len(new_rows)} reconstructed) to compare-history.csv")
    # Keep the JSON twin in step with the CSV; archive_block() relabels on re-render.
    jp = os.path.join(a.site_dir, "data", "compare-history.json")
    if os.path.exists(jp):
        with open(jp, encoding="utf-8") as f:
            j = json.load(f)
        j["hours"] = len(merged)
        j["rows"] = sorted(merged, key=lambda r: r["hour_utc"])
        j["reconstructed_hours"] = sum(1 for r in merged if r.get("reconstructed") == "yes")
        with open(jp, "w", encoding="utf-8") as f:
            json.dump(j, f, indent=2, ensure_ascii=False); f.write("\n")
        print(f"updated {jp}")
    print("next: python3 tools/update_compare.py --refresh-archive  (re-render the archive block)")


if __name__ == "__main__":
    sys.exit(main())
