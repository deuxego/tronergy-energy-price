# TRON energy price — live data, dataset, SDKs and API reference (Tronergy)

Static pages that publish Tronergy's TRON energy price as open, verifiable data.
Tronergy rents TRON energy for USDT-TRC20 transfers (tronergy.io); this repo is the
public data/tooling layer around the keyless price API.

**Live site:** https://deuxego.github.io/tronergy-energy-price/

## What is here

| Page | What it shows |
|---|---|
| [`index.html`](https://deuxego.github.io/tronergy-energy-price/) | Live cost of 65,000 / 131,000 energy vs burning TRX, with timestamp |
| [`cheapest-time.html`](https://deuxego.github.io/tronergy-energy-price/cheapest-time.html) | Average price by UTC hour (last 7 days); cheapest window 04:00–06:00 UTC, dearest 17:00–19:00 UTC |
| [`usdt-trc20-fees-at-volume.html`](https://deuxego.github.io/tronergy-energy-price/usdt-trc20-fees-at-volume.html) | Monthly cost for 1,000 to 100,000 transfers, with a live calculator |
| [`gasless-trc20-api.html`](https://deuxego.github.io/tronergy-energy-price/gasless-trc20-api.html) | Sending USDT with zero TRX in the sender's wallet (`sponsored_broadcast`, batch up to 100) |
| [`compare.html`](https://deuxego.github.io/tronergy-energy-price/compare.html) | Timestamped price comparison of all active providers on the TEnergy board (16 at 2026-12-20 07:00 UTC) with Tronergy shown from its own public API |
| [`price-api.html`](https://deuxego.github.io/tronergy-energy-price/price-api.html) | Reference for the public price endpoints |
| [`data.html`](https://deuxego.github.io/tronergy-energy-price/data.html) | The hourly dataset below, with methodology |
| [`widget.html`](https://deuxego.github.io/tronergy-energy-price/widget.html) | Embeddable live price widget |
| [`python-sdk.html`](https://deuxego.github.io/tronergy-energy-price/python-sdk.html), [`node-sdk.html`](https://deuxego.github.io/tronergy-energy-price/node-sdk.html) | Single-file SDKs (`sdk/`) |
| [`mcp-server.html`](https://deuxego.github.io/tronergy-energy-price/mcp-server.html) | Read-only MCP server for AI agents (`mcp/`) |

[`llms.txt`](https://deuxego.github.io/tronergy-energy-price/llms.txt) is an index of
all of the above for AI crawlers.

## Keyless price API (CORS open)

```
GET https://apiv2.tronergy.io/api/relayer_tron/public/rate?energy=65000
GET https://apiv2.tronergy.io/api/relayer_tron/public/rate?energy=131000
GET https://apiv2.tronergy.io/api/relayer_tron/public/price-history?hours=168&energy=65000
```

`rate` returns `priceTrx`, `sunPerEnergy`, `billedEnergy`, `quotedAt`.
Prices are market-based and move hourly: over the 7 days to 2026-12-20 06:00 UTC the
65,000-energy price ranged **1.03 – 2.0427 TRX**, with the low in the 04:00–05:00 UTC
hour and the high at 16:00 UTC.

## Dataset

`data/tron-energy-price-hourly.csv` and `.json` — 24 rows (UTC hour, average, min, max)
over the trailing 7 days, regenerated from the public price-history endpoint.
Licence **CC BY 4.0**, credit "Tronergy, tronergy.io".
Generator: `tools/update_hourly_dataset.py` in the growth workspace.

## Local preview

Static HTML, no build step:

```sh
python3 -m http.server 8000
```

Prices in the pages are fetched in the browser from the public API; the static
numbers are snapshots with their timestamps printed next to them.
