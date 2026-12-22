#!/usr/bin/env python3
"""Submit the microsite URLs to IndexNow (Bing/Yandex/Seznam/Naver) after a push.

Key file lives in the site repo root: <key>.txt  and must be live at
https://deuxego.github.io/tronergy-energy-price/<key>.txt before submitting.

Usage: SSL_CERT_FILE=/etc/ssl/cert.pem python3 tools/indexnow_submit.py [key]
(python.org macOS Python 3.14 needs SSL_CERT_FILE; system python3 works without it)
"""
import json, sys, urllib.request

BASE = "https://deuxego.github.io/tronergy-energy-price/"
HOST = "deuxego.github.io"
PATHS = ["", "cheapest-time.html", "widget.html", "usdt-trc20-fees-at-volume.html",
         "gasless-trc20-api.html", "price-api.html", "python-sdk.html", "node-sdk.html",
         "mcp-server.html", "data.html", "llms.txt", "compare.html",
         "data/compare-snapshot.json", "data/compare-history.csv",
         "data/compare-history.json", "market-by-hour.html",
         "data/market-by-hour.json", "uptime.html"]

def main():
    key = sys.argv[1] if len(sys.argv) > 1 else "5243851490243b5d49a58affeb4ebdab"
    key_location = f"{BASE}{key}.txt"
    # fail loudly if the key file is not live — IndexNow rejects the whole batch otherwise
    with urllib.request.urlopen(key_location, timeout=20) as r:
        live = r.read().decode().strip()
    if live != key:
        raise SystemExit(f"key file mismatch at {key_location}: {live!r}")
    body = json.dumps({"host": HOST, "key": key, "keyLocation": key_location,
                       "urlList": [BASE + p for p in PATHS]}).encode()
    req = urllib.request.Request("https://api.indexnow.org/indexnow", data=body,
                                 headers={"Content-Type": "application/json; charset=utf-8"},
                                 method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        print("IndexNow:", r.status, r.reason, f"({len(PATHS)} urls)")

if __name__ == "__main__":
    main()
