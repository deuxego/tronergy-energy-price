#!/usr/bin/env python3
"""Settle archive rows whose Tronergy quote changed inside its own hour.

price-history buckets are not append-only while the hour is running: the
00:00Z bucket read 21.8996 SUN when the 00:49Z snapshot was written and
21.8689 SUN by 01:04Z (a later reprice inside the same hour). A snapshot
taken mid-hour therefore stores a provisional Tronergy price; audit_archive.py
then reports it as a mismatch against the settled bucket.

This tool re-checks every CLOSED hour in compare-history.csv against the
settled price-history quote. If they differ by more than 0.01 SUN it rebuilds
the Tronergy side (price, rank, cheaper count, gap) from recorded board
history with the same rules as backfill_compare_history.py, keeps the row's
original snapshot_as_of, and flags the row reconstructed=yes (it is no longer
a live snapshot). Rows that match are untouched - a second run changes nothing.

Exit codes: 0 = in sync / settled, 1 = mismatches found with --dry-run,
3 = price-history unreachable (nothing written).
"""
import argparse, os, sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import backfill_compare_history as B  # noqa: E402

TOL = 0.01


def settled_hours(now=None):
    """UTC hours that have fully elapsed (the previous hour is the last closed one)."""
    now = now or datetime.now(timezone.utc)
    return now.replace(minute=0, second=0, microsecond=0)


def fetch_histories(hours, universe="live"):
    board = B.fetch(B.BOARD)
    providers = board.get("providers", [])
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
            h = B.fetch(B.HIST.format(h=hours, slug=slug))
        except Exception:  # noqa: BLE001
            failed.append(slug)
            continue
        pts = h.get("points") or []
        if pts:
            histories[slug] = (p.get("name") or slug, pts)
    return providers, histories, failed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site-dir", default=B.DEFAULT_SITE)
    ap.add_argument("--hours", type=int, default=168)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--universe", choices=["live", "all"], default="live")
    a = ap.parse_args()

    csv_path = os.path.join(a.site_dir, "data", "compare-history.csv")
    rows = B.read_rows(csv_path)
    try:
        ph = B.fetch(B.PRICE_HIST.format(h=a.hours))
    except Exception as e:  # noqa: BLE001
        print(f"Tronergy price-history unreachable ({e}) - nothing written")
        return 3
    our = B.us_prices_from_history(ph)
    cutoff = settled_hours()

    candidates = []
    for r in rows:
        hk = r["hour_utc"][:13]
        if B.hour_key(r["hour_utc"]) >= cutoff:
            continue  # hour still open - its bucket is provisional by design
        if hk not in our or our[hk][2] != "quote" or not r.get("tronergy_sun"):
            continue
        try:
            stored = float(r["tronergy_sun"])
        except ValueError:
            continue
        if abs(stored - our[hk][0]) > TOL:
            candidates.append((r, hk))

    print(f"archive: {len(rows)} rows, {len(our)} price-history points; "
          f"{len(candidates)} closed row(s) differ from the settled quote by > {TOL} SUN")
    for r, hk in candidates:
        print(f"  {r['hour_utc']}  stored {r['tronergy_sun']} SUN -> settled {B.sun_str(our[hk][0])} SUN / {our[hk][1]:.4f} TRX")
    if not candidates:
        print("in sync with price-history")
        return 0
    if a.dry_run:
        print(f"dry run: would settle {len(candidates)} row(s)")
        return 1

    providers, histories, failed = fetch_histories(a.hours, a.universe)
    print(f"board history: {len(histories)} providers with data, {len(failed)} failed")
    changed = 0
    for r, _hk in candidates:
        new = B.reconstruct_hour(r["hour_utc"], histories, our, len(providers))
        if not new:
            print(f"  {r['hour_utc']}  no board history - left as is")
            continue
        new["snapshot_as_of"] = r.get("snapshot_as_of") or new["snapshot_as_of"]
        new["reconstructed"] = "yes"
        r.update(new)
        changed += 1
        print(f"  settled {r['hour_utc']}: cheapest {r['cheapest_sun']} SUN ({r['cheapest_providers']}), "
              f"ours {r['tronergy_sun']} SUN / {r['tronergy_trx_65k']} TRX, rank {r['rank_if_listed']}/{r['rows_compared']}, "
              f"gap {r['gap_to_cheapest_trx']}, active {r['board_active']}")
    if not changed:
        print("nothing written")
        return 0
    B.write_rows(csv_path, rows)
    print(f"wrote {len(rows)} rows ({changed} settled) to compare-history.csv")
    jp = os.path.join(a.site_dir, "data", "compare-history.json")
    if os.path.exists(jp):
        import json
        with open(jp, encoding="utf-8") as f:
            j = json.load(f)
        j["hours"] = len(rows)
        j["rows"] = sorted(rows, key=lambda x: x["hour_utc"])
        j["reconstructed_hours"] = sum(1 for x in rows if x.get("reconstructed") == "yes")
        with open(jp, "w", encoding="utf-8") as f:
            json.dump(j, f, indent=2, ensure_ascii=False); f.write("\n")
        print(f"updated {jp}")
    print("next: python3 tools/update_compare.py --refresh-archive")
    return 0


if __name__ == "__main__":
    sys.exit(main())
