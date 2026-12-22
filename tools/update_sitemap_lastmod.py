#!/usr/bin/env python3
"""Set <lastmod> in sitemap.xml to the date each page really changed.

Why this exists: the sitemap was hand-edited, so lastmod stuck at the day the page
was first written while the pages themselves are regenerated every 2 h (compare.html,
index.html, data, cheapest-time). A lastmod that is older than the real change tells a
crawler "nothing new here" for a page that changes hourly — Google ignores lastmod
entirely if it is found to be systematically wrong.

Rule (no guesses, per file):
  * file modified in the git worktree vs HEAD (or untracked) -> today's UTC date
  * otherwise -> the date of the last commit that touched that file
  * file unknown to git -> left untouched (printed as a warning)

Run: python3 tools/update_sitemap_lastmod.py [--site content/site] [--dry-run]
"""
import argparse
import os
import re
import subprocess
import sys
from datetime import datetime, timezone


def git(site, *args):
    r = subprocess.run(["git", "-C", site, *args], capture_output=True, text=True)
    if r.returncode != 0:
        return None
    return r.stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default=None)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    here = os.path.dirname(os.path.abspath(__file__))
    site = a.site or (os.path.join(os.path.dirname(here), "content", "site")
                      if os.path.isdir(os.path.join(os.path.dirname(here), "content", "site"))
                      else os.path.dirname(here))
    smp = os.path.join(site, "sitemap.xml")
    xml = open(smp, encoding="utf-8").read()

    st = git(site, "status", "--porcelain") or ""
    dirty = {ln[3:].strip() for ln in st.splitlines() if ln.strip()}
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    base = re.search(r"<loc>(.*)</loc>", xml).group(1).rsplit("/", 1)[0] + "/"

    def url_to_file(loc):
        if not loc.startswith(base):
            return None
        rel = loc[len(base):] or "index.html"
        return "index.html" if rel.endswith("/") or rel == "" else rel

    changes, missing = [], 0
    def repl(m):
        nonlocal missing
        loc, lm = m.group(1), m.group(2)
        rel = url_to_file(loc)
        if rel is None:
            return m.group(0)
        new = None
        if rel in dirty:
            new = today
        else:
            d = git(site, "log", "-1", "--format=%cs", "--", rel)
            if d and d.strip():
                new = d.strip()
        if not new:
            missing += 1
            print(f"  warn: no git date for {rel} — lastmod left as {lm}")
            return m.group(0)
        if new != lm:
            changes.append((rel, lm, new))
        return f"<loc>{loc}</loc><lastmod>{new}</lastmod>"

    out = re.sub(r"<loc>([^<]*)</loc><lastmod>([^<]*)</lastmod>", repl, xml)
    for rel, old, new in changes:
        print(f"  {rel}: {old} -> {new}")
    if a.dry_run:
        print(f"dry run: {len(changes)} lastmod change(s), {missing} unresolved")
        return
    if out != xml:
        open(smp, "w", encoding="utf-8").write(out)
    print(f"sitemap lastmod: {len(changes)} updated, {missing} unresolved, file {'written' if out != xml else 'unchanged'}")


if __name__ == "__main__":
    main()
