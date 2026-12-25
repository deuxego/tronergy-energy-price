#!/usr/bin/env python3
"""Link + endpoint health check for the Tronergy microsite and public properties.

Why: on 2026-12-21 the main site's /docs route went from 200 to 404 (docs moved to
docs.tronergy.io/docs). Nothing we had published linked to it, but nothing would
have told us either. This tool crawls every live microsite page, extracts each
href/src, resolves relative links against the live base, and checks every unique
URL. It also probes the Tronergy properties the pages and pitches rely on.

Three buckets:
  LINKS      every href/src found on the live microsite pages -> must be 200/2xx
  ENDPOINTS  Tronergy properties (site, docs, health, public API) -> must be 2xx
  LEGACY     retired-looking paths, reported only, never fails the run
             (tronergy.io/docs returned 200 at 2026-12-20 22:35Z, 404 at 2026-12-21 00:40Z)

Exit code 1 if anything in LINKS or ENDPOINTS is not 2xx (network errors included).
Nothing is inferred: every status is the one observed at run time.

Usage:
  python3 tools/check_links.py                 # check the live site
  python3 tools/check_links.py --offline       # parse content/site/*.html instead
  python3 tools/check_links.py --json reports/link-health.json
"""
import argparse, glob, json, os, re, ssl, sys, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

BASE = "https://vladyslav-prytula.github.io/tronergy-energy-price/"
PAGES = ["", "cheapest-time.html", "widget.html", "usdt-trc20-fees-at-volume.html",
         "gasless-trc20-api.html", "price-api.html", "python-sdk.html", "node-sdk.html",
         "mcp-server.html", "data.html", "uptime.html",
         "who-pays-usdt-fees.html", "tron-fee-statistics.html"]

ENDPOINTS = [
    "https://tronergy.io/",
    "https://tronergy.io/price",
    "https://tronergy.io/business",
    "https://tronergy.io/llms.txt",
    "https://tronergy.io/sitemap.xml",
    "https://tronergy.io/robots.txt",
    "https://docs.tronergy.io/docs/quickstart",
    "https://docs.tronergy.io/docs/guides/send-usdt",
    "https://api.tronergy.io/api/health",
    "https://apiv2.tronergy.io/api/relayer_tron/public/rate?energy=65000",
]
LEGACY = ["https://tronergy.io/docs", "https://tronergy.io/docs/"]

HREF_RE = re.compile(r'(?:href|src)="([^"]+)"')
UA = "TronergyLinkCheck/1.0 (+https://tronergy.io)"


def _ssl_context():
    """python.org builds on macOS have no default CA bundle; use certifi, then the
    macOS system bundle, before falling back to the interpreter default."""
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


def fetch(url, timeout=25):
    """Return (status, error). Follows redirects (urllib default)."""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
            r.read(1)  # touch the body so the status is real
            return r.status, None
    except urllib.error.HTTPError as e:
        return e.code, None
    except Exception as e:  # noqa: BLE001 - report the exact failure
        return None, f"{type(e).__name__}: {e}"


def ok(status):
    return status is not None and 200 <= status < 300


def collect_links(offline_root):
    """Return {url: [where]} for every href/src on the pages."""
    sources = []
    if offline_root:
        for p in PAGES:
            f = os.path.join(offline_root, p or "index.html")
            if os.path.exists(f):
                sources.append((p or "index.html", open(f).read()))
    else:
        for p in PAGES:
            st, err = fetch(BASE + p)
            if not ok(st):
                sources.append((p or "index.html", f"__FETCH_FAILED__ {st} {err}"))
                continue
            req = urllib.request.Request(BASE + p, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=25, context=SSL_CTX) as r:
                sources.append((p or "index.html", r.read().decode("utf-8", "replace")))

    links = {}
    failed_pages = []
    for page, html in sources:
        if html.startswith("__FETCH_FAILED__"):
            failed_pages.append((page, html.split(" ", 1)[1]))
            continue
        for raw in HREF_RE.findall(html):
            u = raw.split("#")[0].strip()
            if not u or u.startswith(("mailto:", "data:", "javascript:")):
                continue
            if u.startswith("//"):
                u = "https:" + u
            elif u.startswith("/"):
                u = "https://vladyslav-prytula.github.io" + u
            elif not u.startswith("http"):
                u = BASE + u.lstrip("./")
            links.setdefault(u, [])
            if page not in links[u]:
                links[u].append(page)
    return links, failed_pages


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="parse content/site/*.html, skip fetching pages")
    ap.add_argument("--root", help="directory for --offline (default: content/site)")
    ap.add_argument("--json", dest="json_out")
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()

    root = None
    if a.offline:
        root = a.root or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "content", "site")
    links, failed_pages = collect_links(root)

    jobs = [(u, "LINKS") for u in sorted(links)] + [(u, "ENDPOINTS") for u in ENDPOINTS] + [(u, "LEGACY") for u in LEGACY]
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        results = list(ex.map(lambda j: (j[0], j[1], fetch(j[0])), jobs))

    buckets = {"LINKS": [], "ENDPOINTS": [], "LEGACY": []}
    for url, kind, (st, err) in results:
        buckets[kind].append({"url": url, "status": st, "error": err,
                              "where": links.get(url, []) if kind == "LINKS" else [],
                              "ok": ok(st)})

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"link check {now}  pages={len(PAGES)}  links={len(buckets['LINKS'])}  "
          f"endpoints={len(buckets['ENDPOINTS'])}  legacy={len(buckets['LEGACY'])}")

    bad = False
    for page, err in failed_pages:
        print(f"  PAGE FAILED  {page}  {err}")
        bad = True

    for kind in ("LINKS", "ENDPOINTS"):
        fails = [r for r in buckets[kind] if not r["ok"]]
        print(f"{kind}: {len(buckets[kind]) - len(fails)}/{len(buckets[kind])} ok")
        for r in fails:
            bad = True
            detail = r["error"] or f"HTTP {r['status']}"
            where = f"  (on {', '.join(r['where'])})" if r["where"] else ""
            print(f"  FAIL {r['url']}  {detail}{where}")

    print("LEGACY (informational):")
    for r in buckets["LEGACY"]:
        print(f"  {r['status'] or r['error']}  {r['url']}")

    if a.json_out:
        os.makedirs(os.path.dirname(a.json_out), exist_ok=True)
        json.dump({"checked_at": now, "base": BASE, "pages": PAGES,
                   "failed_pages": failed_pages, **buckets,
                   "ok": not bad}, open(a.json_out, "w"), indent=1)
        print("wrote", a.json_out)

    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
