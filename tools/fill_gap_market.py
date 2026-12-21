#!/usr/bin/env python3
"""Market-side figures for archive hours that have no Tronergy snapshot.

While apiv2.tronergy.io is unreachable no hourly comparison row can be written,
so compare.html shows those hours as gaps. The market half of each gap hour is
still recoverable from the TEnergy per-provider history (it keeps >=720 h), so
this tool records, for every gap hour in data/compare-history.csv, what the
board looked like that hour:

  cheapest SUN, cheapest provider(s), median SUN (and mean/max), number of
  providers counted, and the observation timestamp used.

Rule (same as a live snapshot and as tools/backfill_compare_history.py): each
active provider contributes the last 1h quote inside the hour; the latest such
observation is the reference minute; only providers reporting within 120 s of it
count. Universe = providers active and taking orders on the board now (the
history endpoint carries no stale/off flag).

Output: data/compare-history-gaps.json  (read by tools/update_compare.py, which
renders the gap rows with those three columns marked and the Tronergy columns
left empty). No Tronergy price is ever estimated or carried over here.

Usage:
  python3 tools/fill_gap_market.py            # fetch and write
  python3 tools/fill_gap_market.py --dry-run  # print only
"""
import argparse, csv, json, os, ssl, sys, urllib.request
from datetime import datetime, timedelta, timezone

UA = "Mozilla/5.0 (compatible; tronergy-growth-bot/1.0)"
BOARD = "https://api.tenergy.me/v1/market"
HIST = "https://api.tenergy.me/v1/market/history?hours={h}&slug={slug}"
OUT_NAME = "compare-history-gaps.json"

_here = os.path.dirname(os.path.abspath(__file__))
if os.path.isdir(os.path.join(_here, "..", "content", "site")):
    ROOT = os.path.dirname(_here); DEFAULT_SITE = os.path.join(ROOT, "content", "site")
else:
    DEFAULT_SITE = os.path.dirname(_here)


def _ssl_context():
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


def hour_key(h):
    return datetime.strptime(h[:13], "%Y-%m-%dT%H").replace(tzinfo=timezone.utc)


def gap_hours(rows, now=None):
    """Hours from the first archived row to the last fully-elapsed hour with no Tronergy row."""
    have = {r["hour_utc"] for r in rows if r.get("tronergy_sun")}
    if not rows:
        return []
    now = now or datetime.now(timezone.utc)
    end = max(hour_key(rows[-1]["hour_utc"]),
              now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=1))
    out, cur = [], hour_key(rows[0]["hour_utc"])
    while cur <= end:
        k = cur.strftime("%Y-%m-%dT%H:00Z")
        if k not in have:
            out.append(k)
        cur += timedelta(hours=1)
    return out


def market_for_hour(hk, histories):
    """{cheapest_sun, cheapest_providers, median_sun, mean_sun, max_sun, providers, as_of} or None."""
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
            active.append((sun, name))
    if not active:
        return None
    active.sort(key=lambda t: (t[0], t[1].lower()))
    suns = [s for s, _ in active]
    n = len(suns)
    cheapest = suns[0]
    med = suns[n // 2] if n % 2 else (suns[n // 2 - 1] + suns[n // 2]) / 2
    return {
        "cheapest_sun": sun_str(cheapest),
        "cheapest_providers": "; ".join(nm for s, nm in active if s == cheapest),
        "median_sun": sun_str(med),
        "mean_sun": f"{sum(suns) / n:.4f}",
        "max_sun": sun_str(suns[-1]),
        "providers": n,
        "as_of": ref,
    }


def read_rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if r.get("hour_utc")]


def build(site_dir, hours=720, log=print):
    rows = read_rows(os.path.join(site_dir, "data", "compare-history.csv"))
    gaps = gap_hours(rows)
    if not gaps:
        log("no gap hours - nothing to do")
        return {}
    log(f"archive: {len(rows)} rows, {len(gaps)} gap hours: {', '.join(g[:16] for g in gaps)}")
    board = fetch(BOARD)
    providers = board.get("providers", [])
    live_active = [p for p in providers
                   if not p.get("stale") and not p.get("off_for_orders")
                   and p.get("price_sun_1h") is not None]
    histories, failed = {}, []
    for p in live_active:
        slug = p.get("slug")
        if not slug:
            continue
        try:
            h = fetch(HIST.format(h=hours, slug=slug))
        except Exception:  # noqa: BLE001
            failed.append(slug)
            continue
        pts = h.get("points") or []
        if pts:
            histories[slug] = (p.get("name") or slug, pts)
    log(f"board: {len(providers)} providers at {board.get('as_of')}, {len(live_active)} active now; "
        f"history for {len(histories)} ({len(failed)} failed)")
    out = {}
    for g in gaps:
        m = market_for_hour(g[:13], histories)
        if m:
            out[g] = m
            log(f"  {g}  cheapest {m['cheapest_sun']} SUN ({m['cheapest_providers']})  median {m['median_sun']}  "
                f"n={m['providers']}  as of {m['as_of']}")
        else:
            log(f"  {g}  no board observation recorded")
    return {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "source": "api.tenergy.me/v1/market/history?hours=%d per provider; last 1h quote inside the hour; "
                      "providers reporting within 120 s of the latest observation" % hours,
            "universe": "providers active and taking orders on the board at generation time",
            "board_providers_total": len(providers), "board_active_now": len(live_active),
            "hours": out}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site-dir", default=DEFAULT_SITE)
    ap.add_argument("--hours", type=int, default=720)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    doc = build(a.site_dir, a.hours)
    if not isinstance(doc, dict) or not doc.get("hours"):
        print("nothing written (no gap hour had board data)")
        return 1
    if a.dry_run:
        print(f"dry run: {len(doc['hours'])} gap hours would be filled (market side only)")
        return 0
    p = os.path.join(a.site_dir, "data", OUT_NAME)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"wrote {p} ({len(doc['hours'])} hours)")
    print("next: python3 tools/update_compare.py --refresh-archive")
    return 0


if __name__ == "__main__":
    sys.exit(main())
