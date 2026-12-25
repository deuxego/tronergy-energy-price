#!/usr/bin/env python3
"""Make the microsite sitemap discoverable without the origin root.

Why: the site is a GitHub Pages project site (vladyslav-prytula.github.io/tronergy-energy-price/).
Crawlers only read robots.txt at the origin root, and there is none (APPROVALS L,
2026-12-22). The only Sitemap: directive we can publish sits under the project
path and is never read. This adds

    <link rel="sitemap" type="application/xml" href=".../sitemap.xml">

to the <head> of every page (the documented discovery path for Bing/Yandex), and
keeps it in the template inside the three generator tools so the hourly rebuilds
do not drop it. Google ignores rel=sitemap — for Google the sitemap still needs
the origin root (APPROVALS L) or a Search Console submission (F6); this is the
part that is in our hands.

Idempotent. Run: python3 tools/add_sitemap_link.py
"""
import glob, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, "content", "site")
SITEMAP = "https://vladyslav-prytula.github.io/tronergy-energy-price/sitemap.xml"
LINK = f'<link rel="sitemap" type="application/xml" href="{SITEMAP}">'
ANCHOR = re.compile(r'^(<link rel="canonical" href="[^"]+">)[ \t]*$', re.M)


def patch(text):
    """Return (new_text, changed). Inserts LINK after the canonical line, once."""
    if 'rel="sitemap"' in text:
        return text, False
    if not ANCHOR.search(text):
        return text, None  # no canonical -> report, do not guess
    return ANCHOR.sub(lambda m: m.group(1) + "\n" + LINK, text, count=1), True


def main():
    targets = sorted(glob.glob(os.path.join(SITE, "*.html")))
    targets += [os.path.join(ROOT, "tools", n) for n in
                ("update_compare.py", "build_uptime_page.py", "build_market_by_hour.py")]
    targets += [os.path.join(SITE, "tools", n) for n in
                ("update_compare.py", "build_uptime_page.py", "build_market_by_hour.py")]
    changed = same = skipped = 0
    for path in targets:
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            src = f.read()
        new, res = patch(src)
        if res is None:
            print(f"  skip (no canonical): {os.path.relpath(path, ROOT)}")
            skipped += 1
            continue
        if not res:
            same += 1
            continue
        with open(path, "w", encoding="utf-8") as f:
            f.write(new)
        print(f"  added: {os.path.relpath(path, ROOT)}")
        changed += 1
    print(f"sitemap link: {changed} updated, {same} already had it, {skipped} skipped (no canonical)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
