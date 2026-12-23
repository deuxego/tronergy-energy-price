#!/usr/bin/env python3
"""Audit data/compare-history.csv against the public Tronergy price-history.

Every archive row carries a Tronergy quote stamped with an hour label. The
hourly price-history endpoint (`basis=quote` only) is the authoritative record
of the quote for each hour, so any row whose quote does not match that hour's
point is a mislabelled row (e.g. a live snapshot taken seconds after the
repricer fired, which snags the *next* hour's quote).

    python3 tools/audit_archive.py [--site-dir DIR] [--price-history-file F]
Exit 0 = every row matches, 1 = mismatches (printed), 2 = could not check.
"""
import argparse, csv, json, os, ssl, sys, urllib.request

PH = "https://apiv2.tronergy.io/api/relayer_tron/public/price-history?hours=168&energy=65000"
UA = "Mozilla/5.0 (compatible; tronergy-growth-bot/1.0)"
_here = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SITE = os.path.join(os.path.dirname(_here), "content", "site")


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=40, context=ctx) as r:
        return json.loads(r.read().decode())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site-dir", default=DEFAULT_SITE)
    ap.add_argument("--price-history-file")
    ap.add_argument("--tol", type=float, default=0.01, help="SUN tolerance (default 0.01)")
    a = ap.parse_args()

    csv_path = os.path.join(a.site_dir, "data", "compare-history.csv")
    rows = [r for r in csv.DictReader(open(csv_path)) if r.get("hour_utc")]
    try:
        data = json.load(open(a.price_history_file)) if a.price_history_file else fetch(PH)
    except Exception as e:  # noqa: BLE001
        print(f"could not read price-history: {e}")
        return 2
    ph = {p["time"][:13]: p for p in data.get("points", [])}

    bad = checked = 0
    for r in rows:
        k = r["hour_utc"][:13]
        p = ph.get(k)
        if p is None:
            print(f"  no price-history point  {r['hour_utc']}")
            bad += 1
            continue
        if p.get("basis") != "quote":
            print(f"  basis={p.get('basis')}  {r['hour_utc']} archive={r['tronergy_sun']}")
            bad += 1
            continue
        checked += 1
        if abs(float(r["tronergy_sun"]) - float(p["sunPerEnergy"])) > a.tol:
            bad += 1
            print(f"  MISMATCH {r['hour_utc']} archive={r['tronergy_sun']} "
                  f"price-history={p['sunPerEnergy']} (hour {k[11:16]}Z)")
    print(f"{len(rows)} rows, {checked} checked, {bad} mismatched "
          f"(price-history {len(ph)} hourly points, tol {a.tol} SUN)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
