#!/usr/bin/env python3
"""Flag a stale price on the public pages when the Tronergy price API is down.

Why: when apiv2.tronergy.io stops answering (it returned 502 on every path from
18:13Z on 2026-12-20), the update scripts fail and the pages keep showing the
last successful quote. The stamp says when it was quoted, but a visitor doing a
quick scan (or a crawler reading the HTML) sees "1.55 TRX" with no warning.

This tool reads the quote time already written into the static HTML, and if it is
older than --max-age-min it inserts a visible notice right under the price block
(index.html) and the snapshot paragraph (compare.html). Idempotent: the notice
lives between marker comments and is REPLACED each run, or REMOVED as soon as the
pages carry a fresh quote again (call with the same tool after a good update).

No network access. Nothing is invented: the ages are computed from the timestamps
that are already in the HTML and from the current UTC time.

Run:  python3 tools/mark_stale.py [--max-age-min 90] [--now 2026-12-20T20:30:00Z] [--root DIR]
"""
import argparse, json, os, re, sys
from datetime import datetime, timezone

DEFAULT_MAX_AGE = 90  # minutes; our refreshes run at least hourly

STYLE = ("border:1px solid #b45309;background:#fff7ed;color:#7c2d12;"
         "border-radius:10px;padding:12px 14px;margin:12px 0;font-size:14px;line-height:1.5")

IDX_MARK_S, IDX_MARK_E = "<!--STATIC:STALE:INDEX-->", "<!--/STATIC:STALE:INDEX-->"
CMP_MARK_S, CMP_MARK_E = "<!--STATIC:STALE:COMPARE-->", "<!--/STATIC:STALE:COMPARE-->"

QUOTE_RE = re.compile(r"Price quoted (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) UTC")
SNAP_RE = re.compile(r"(Snapshot taken )(\d{4}-\d{2}-\d{2} \d{2}:\d{2}) UTC")
STAMP_P_RE = re.compile(r'(<p class="muted" id="stamp">.*?</p>)', re.S)
AFFIL_P_RE = re.compile(r'(<p class="muted">Affiliation disclosed:.*?</p>)', re.S)

RATE_URL = "https://apiv2.tronergy.io/api/relayer_tron/public/rate?energy=65000"


def parse_utc(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)


def human(age_min):
    m = int(round(age_min))
    h, m = divmod(m, 60)
    if h and m:
        return f"{h} h {m} min"
    if h:
        return f"{h} h"
    return f"{m} min"


def _strip(src, ms, me):
    # drop the block plus the single newline separator inserted with it, so that
    # re-inserting produces byte-identical HTML (idempotent across runs)
    return re.sub(r"\n?" + re.escape(ms) + r".*?" + re.escape(me), "", src, count=1, flags=re.S)


def _insert_after(src, pat, block, ms, me, label):
    """Remove any existing notice, then insert `block` right after pat.group(1)."""
    src = _strip(src, ms, me)
    m = pat.search(src)
    if not m:
        raise SystemExit(f"mark_stale: anchor not found in {label}")
    return src[:m.end()] + "\n" + block + src[m.end():]


def index_notice(quote_dt, age_min, now):
    return (f"{IDX_MARK_S}\n"
            f'<div id="staleNotice" style="{STYLE}"><strong>Price feed is stale — this quote is '
            f'{human(age_min)} old.</strong> Tronergy\u2019s public price API has not returned a newer '
            f"quote since {quote_dt.strftime('%Y-%m-%d %H:%M')} UTC; this page was last regenerated "
            f"{now.strftime('%Y-%m-%d %H:%M')} UTC. The figures below are the last published quote, "
            f'not a current price. Check <a href="{RATE_URL}">the public rate endpoint</a> directly.'
            f"\n</div>\n{IDX_MARK_E}")


def compare_notice(snap_dt, age_min, now):
    return (f"{CMP_MARK_S}\n"
            f'<div id="staleNotice" style="{STYLE}"><strong>This comparison is stale — the snapshot is '
            f'{human(age_min)} old.</strong> The data could not be refreshed since '
            f"{snap_dt.strftime('%Y-%m-%d %H:%M')} UTC (checked {now.strftime('%Y-%m-%d %H:%M')} UTC): "
            f"Tronergy\u2019s public price API is not returning a quote. Other providers\u2019 prices below "
            f"are the {snap_dt.strftime('%H:%M')} UTC board values and Tronergy\u2019s row is its last "
            f"published quote \u2014 neither is a current price."
            f"\n</div>\n{CMP_MARK_E}")


def apply(root, now=None, max_age_min=DEFAULT_MAX_AGE):
    now = now or datetime.now(timezone.utc)
    res = {"checked_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "max_age_min": max_age_min, "pages": {}}

    idx_path = os.path.join(root, "index.html")
    src = open(idx_path, encoding="utf-8").read()
    q = QUOTE_RE.search(src)
    if not q:
        raise SystemExit("mark_stale: no 'Price quoted … UTC' in index.html")
    qdt = parse_utc(q.group(1))
    age = (now - qdt).total_seconds() / 60.0
    if age > max_age_min:
        src = _insert_after(src, STAMP_P_RE, index_notice(qdt, age, now), IDX_MARK_S, IDX_MARK_E, "index.html")
        action = "notice_added"
    else:
        src = _strip(src, IDX_MARK_S, IDX_MARK_E)
        action = "fresh_notice_removed" if IDX_MARK_S in open(idx_path, encoding="utf-8").read() else "fresh_no_notice"
    open(idx_path, "w", encoding="utf-8").write(src)
    res["pages"]["index.html"] = {"quote": qdt.strftime("%Y-%m-%dT%H:%MZ"), "age_min": round(age, 1), "action": action}

    cmp_path = os.path.join(root, "compare.html")
    if os.path.exists(cmp_path):
        csrc = open(cmp_path, encoding="utf-8").read()
        s = SNAP_RE.search(csrc)
        if s:
            sdt = parse_utc(s.group(2))
            cage = (now - sdt).total_seconds() / 60.0
            if cage > max_age_min:
                csrc = _insert_after(csrc, AFFIL_P_RE, compare_notice(sdt, cage, now), CMP_MARK_S, CMP_MARK_E, "compare.html")
                caction = "notice_added"
            else:
                csrc = _strip(csrc, CMP_MARK_S, CMP_MARK_E)
                caction = "fresh_no_notice"
            open(cmp_path, "w", encoding="utf-8").write(csrc)
            res["pages"]["compare.html"] = {"snapshot": sdt.strftime("%Y-%m-%dT%H:%MZ"), "age_min": round(cage, 1), "action": caction}
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--max-age-min", type=float, default=DEFAULT_MAX_AGE)
    ap.add_argument("--now", help="ISO UTC time, e.g. 2026-12-20T20:30:00Z (testing)")
    a = ap.parse_args()
    now = datetime.fromisoformat(a.now.replace("Z", "+00:00")).astimezone(timezone.utc) if a.now else None
    print(json.dumps(apply(a.root, now=now, max_age_min=a.max_age_min), indent=1))


if __name__ == "__main__":
    main()
