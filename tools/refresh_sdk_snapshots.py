#!/usr/bin/env python3
"""Re-capture the dated SDK/MCP example output on the three developer pages.

python-sdk.html, node-sdk.html and mcp-server.html each print "actual output while
this page was built (date ...)" from an older run. This re-runs the *real* clients
(sdk/tronergy.py, sdk/tronergy.mjs, mcp/tronergy-mcp.mjs over stdio JSON-RPC) against
the live public API and rewrites only those dated blocks, so the pages keep showing
real output instead of a number from whenever they were written.

Run from content/site:  python3 tools/refresh_sdk_snapshots.py [--check]
Exit 1 with --check when a page would change.
"""
import json, os, re, subprocess, sys
from datetime import datetime, timezone
from urllib.request import urlopen

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.dirname(HERE)
NODE = os.environ.get("NODE_BIN", "node")


def run_cmd(args, **kw):
    return subprocess.run(args, capture_output=True, text=True, timeout=120, **kw)


def node_snapshot():
    js = r"""
    import { Tronergy } from "./sdk/tronergy.mjs";
    const tg = new Tronergy();
    const p = await tg.price();
    const h = await tg.priceHistory(168);
    const c = await tg.cheapestHours();
    const pts = (h.points || h).filter(x => x.basis === "quote");
    const last = pts[pts.length - 1];
    console.log(JSON.stringify({ p, last, c }));
    """
    r = run_cmd([NODE, "--input-type=module", "-e", js], cwd=SITE)
    if r.returncode != 0:
        raise SystemExit("node sdk failed: " + r.stderr[-600:])
    return json.loads(r.stdout.strip().splitlines()[-1])


def python_snapshot():
    sys.path.insert(0, os.path.join(SITE, "sdk"))
    from tronergy import Tronergy
    tg = Tronergy()
    p = tg.price()
    h = tg.price_history(hours=168)
    c = tg.cheapest_hours()
    pts = [x for x in h["points"] if x.get("basis") == "quote"]
    return {"p": p, "last": pts[-1], "c": c}


def mcp_call(tool, args=None):
    """One tools/call against mcp/tronergy-mcp.mjs over stdio JSON-RPC."""
    proc = subprocess.Popen([NODE, os.path.join(SITE, "mcp", "tronergy-mcp.mjs")],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, cwd=SITE)

    def send(o):
        proc.stdin.write(json.dumps(o) + "\n"); proc.stdin.flush()

    def recv(want_id):
        while True:
            line = proc.stdout.readline()
            if not line:
                raise SystemExit("mcp server closed: " + proc.stderr.read()[-500:])
            try:
                m = json.loads(line)
            except json.JSONDecodeError:
                continue
            if m.get("id") == want_id:
                return m

    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
              "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                         "clientInfo": {"name": "site-refresh", "version": "1"}}})
        recv(1)
        send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
              "params": {"name": tool, "arguments": args or {}}})
        m = recv(2)
        if "error" in m:
            raise SystemExit(f"mcp {tool} error: {m['error']}")
        content = m["result"]["content"][0]["text"]
        return json.loads(content)
    finally:
        proc.stdin.close(); proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def hr(block):
    return f"{block['hour_utc']} UTC" if "hour_utc" in block else f"{block['utc_hour']:02d}:00 UTC"


def summarize(c):
    ch = c["cheapest_hour"]; cw = c["cheapest_window"]; dh = c["dearest_hour"]
    return {
        "cheap_h": hr(ch), "cheap_v": f"{ch['avg_trx']:.4f}",
        "win": f"{cw['from_utc']}–{cw['to_utc']}" if "from_utc" in cw else f"{cw['start_utc']:02d}:00–{cw['end_utc']:02d}:00",
        "win_v": f"{cw['avg_trx']:.4f}",
        "dear_h": hr(dh), "dear_v": f"{dh['avg_trx']:.4f}",
    }


def main():
    check = "--check" in sys.argv
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    py = python_snapshot()
    nd = node_snapshot()
    mp = mcp_call("get_energy_price")
    mc = mcp_call("get_cheapest_hours", {"hours": 168})
    mc_sum = {
        "cheap_h": mc["cheapestHourUtc"]["utcHour"] + " UTC", "cheap_v": f'{mc["cheapestHourUtc"]["avgTrx"]:.4f}',
        "win": mc["cheapest2hWindow"]["window"].replace(" UTC", ""), "win_v": f'{mc["cheapest2hWindow"]["avgTrx"]:.4f}',
        "dear_h": mc["dearestHourUtc"]["utcHour"] + " UTC", "dear_v": f'{mc["dearestHourUtc"]["avgTrx"]:.4f}',
    }
    changed = []
    for page, snap in (("python-sdk.html", py), ("node-sdk.html", nd)):
        path = os.path.join(SITE, page)
        html = open(path, encoding="utf-8").read()
        p = snap["p"]; last = snap["last"]; s = summarize(snap["c"])
        stamp = now
        new = (f'<p class="muted">Actual output while this page was built ({stamp}): '
               f'<code>{p["priceTrx"]} TRX {p["sunPerEnergy"]} SUN/energy</code>, latest history point '
               f'<code>{last["priceTrx"]}</code> at {last["time"][11:13]}:00Z, cheapest hour '
               f'<code>{s["cheap_h"]} {s["cheap_v"]} TRX avg</code>, cheapest 2-hour window '
               f'<code>{s["win"]} UTC {s["win_v"]} TRX avg</code>, dearest hour '
               f'<code>{s["dear_h"]} {s["dear_v"]} TRX</code>. The price moves hourly')
        pat = re.compile(r'<p class="muted">Actual output while this page was built \([^)]*\):.*?The price moves hourly', re.S)
        m = pat.search(html)
        if not m:
            raise SystemExit(f"{page}: snapshot paragraph not found (phrasing changed)")
        if m.group(0) != new:
            changed.append(page)
            html = html[:m.start()] + new + html[m.end():]
            open(path, "w", encoding="utf-8").write(html)
    # MCP page
    path = os.path.join(SITE, "mcp-server.html")
    html = open(path, encoding="utf-8").read()
    block = json.dumps(mp, indent=2)
    pat = re.compile(r'(<p class="muted">Actual <code>tools/call</code> result for <code>get_energy_price</code> with no arguments, captured while this page was built:\s*</p>\s*<pre><code>)(.*?)(</code></pre>)', re.S)
    m = pat.search(html)
    if not m:
        raise SystemExit("mcp-server.html: tool output block not found")
    new_block = block.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    if m.group(2) != new_block:
        changed.append("mcp-server.html (tool JSON)")
        html = html[:m.start(2)] + new_block + html[m.end(2):]
    plat = re.compile(r'<p class="muted">And for <code>get_cheapest_hours</code> over the last 168 hours:.*?\(quoted [^)]*\)\.', re.S)
    m2 = plat.search(html)
    if not m2:
        raise SystemExit("mcp-server.html: cheapest-hours sentence not found")
    new_s = (f'<p class="muted">And for <code>get_cheapest_hours</code> over the last 168 hours: cheapest hour '
             f'{mc_sum["cheap_h"]} at {mc_sum["cheap_v"]} TRX average, cheapest 2-hour window '
             f'{mc_sum["win"]} UTC at {mc_sum["win_v"]} TRX average, dearest hour {mc_sum["dear_h"]} at '
             f'{mc_sum["dear_v"]} TRX (quoted {now}).')
    if m2.group(0) != new_s:
        changed.append("mcp-server.html (cheapest hours)")
        html = html[:m2.start()] + new_s + html[m2.end():]
    if "mcp-server.html" in " ".join(changed):
        open(path, "w", encoding="utf-8").write(html)
    print(f"sdk snapshots {now}: python {py['p']['priceTrx']} TRX, node {nd['p']['priceTrx']} TRX, mcp {mp['priceTrx']} TRX")
    print("changed:", ", ".join(changed) if changed else "none")
    if check and changed:
        sys.exit(1)


if __name__ == "__main__":
    main()
