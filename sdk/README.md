# Tronergy Python SDK

Single-file Python client for the Tronergy API (https://docs.tronergy.io). Standard library only —
no `pip install`, no dependencies. Python 3.9+.

    curl -O https://raw.githubusercontent.com/deuxego/tronergy-energy-price/main/sdk/tronergy.py

```python
from tronergy import Tronergy, TronergyError

tg = Tronergy()                      # no key: price reads only
print(tg.price()["priceTrx"])        # live price for 65,000 energy
print(tg.cheapest_hours()["cheapest_window"])   # e.g. 04:00-06:00 UTC

tg = Tronergy("omk_1a2b3c4d.<secret>")          # key: relays
op = tg.delegate_energy("TJRabPrwbZy45sbavfcjinPJC18kjpRTv8", 65000)
print(tg.wait(op["operationId"])["status"])
```

## Methods

| Method | API endpoint | Key |
|---|---|---|
| `price(energy=65000)` | `GET /api/relayer_tron/public/rate` | no |
| `price_history(hours=48, energy=65000)` | `GET /api/relayer_tron/public/price-history` | no |
| `cheapest_hours(hours=168, energy=65000)` | computed from price_history | no |
| `estimate(mode, payload, environment="live")` | `POST /api/chain_relayers/portal/estimate` | yes |
| `execute(mode, payload, ...)` | `POST /api/chain_relayers/portal/execute` | yes |
| `delegate_energy(target_address, energy_amount, duration_seconds=3600)` | wraps execute | yes |
| `sponsored_broadcast(signed_tx)` | wraps execute | yes |
| `get_operation(id)`, `wait(id, timeout=120)` | `GET /api/chain_relayers/portal/operations/:id` | yes |
| `list_operations(page, page_size, status, mode, environment, ...)` | `GET /api/chain_relayers/portal/operations` | yes |
| `submit_batch(mode, items)`, `get_batch(id)`, `retry_batch(id)` | `/api/chain_relayers/portal/batch` | yes |
| `stream(operation_id)` | `GET /api/chain_relayers/portal/stream` (SSE) | yes |
| `balance(environment="live")`, `modes()` | gas tank balance, enabled relay modes | yes |

`TronergyError` carries `.status`, `.code` (the API's `error` string, e.g. `SIMULATION_REVERTED`,
`TX_EXPIRED`, `INSUFFICIENT_BALANCE`), `.message`, `.hint`, `.details`.

## Behaviour worth knowing

- Every request runs on TRON mainnet and spends your real balance. There is no sandbox. Start with one
  65,000 energy order. To see the price first, call `price()`; it needs no API key.
- `environment` is always `live`, which is the default, so you can leave it out.
- `execute`/`delegate_energy`/`sponsored_broadcast`/`submit_batch` generate a UUID idempotency key
  when you do not pass one, so a transport-level retry cannot create a second relay.
- Retries: 429 on any method (the request was rejected, nothing ran); 5xx only on GET or on POSTs
  that carry an idempotency key. `Retry-After` is honoured.
- `stream()` ignores `:heartbeat` comments and stops at the first final status.
- HTTPS verification uses the system trust store. On a python.org macOS build where
  `CERTIFICATE_VERIFY_FAILED` appears, run the bundled "Install Certificates.command" once, or set
  `SSL_CERT_FILE=/etc/ssl/cert.pem`.

## Tests

`tests/test_client.py` — `python3 tests/test_client.py` (stdlib `unittest`).

- live: `price`, `price_history`, `cheapest_hours` against apiv2.tronergy.io (skipped if offline)
- offline: every keyed method against a local mock server that mirrors the documented paths,
  headers and body field names (`idempotencyKey`, `quoteId`, `environment`, `batchIdempotencyKey`),
  plus 429 retry, 202/200 handling, error mapping, `wait()` polling and SSE parsing

The live relay endpoints need an account key and are not called by the tests.

# Tronergy Node.js SDK (tronergy.mjs)

Single-file ESM client for the same API — Node 18+ (native `fetch`), no dependencies, no build step.
TypeScript declarations ship next to it in `tronergy.d.mts`; keep both files in the same folder.

    curl -O https://raw.githubusercontent.com/deuxego/tronergy-energy-price/main/sdk/tronergy.mjs

```js
import { Tronergy, TronergyError } from "./tronergy.mjs";

const tg = new Tronergy();                       // no key: price reads only
console.log((await tg.price()).priceTrx);        // live price for 65,000 energy
console.log((await tg.cheapestHours()).cheapest_window);   // e.g. 04:00-06:00 UTC

const relay = new Tronergy("omk_1a2b3c4d.<secret>");       // key: relays
const op = await relay.delegateEnergy("TJRabPrwbZy45sbavfcjinPJC18kjpRTv8", 65000);
console.log((await relay.wait(op.operationId)).status);
```

Methods mirror the Python client in camelCase: `price`, `priceHistory`, `cheapestHours`, `estimate`,
`execute`, `delegateEnergy`, `sponsoredBroadcast`, `getOperation`, `wait`, `listOperations`,
`submitBatch`, `getBatch`, `retryBatch`, `stream` (async iterator over SSE), `balance`, `modes`.
Errors throw `TronergyError` with `.status`, `.code`, `.message`, `.hint`, `.details`, `.body`.

## Tests

    node --test sdk/tests/test_client.mjs      # 14 tests: live price reads + mocked keyed paths

    npx -p typescript@5 tsc --noEmit --strict --target es2022 --module nodenext --moduleResolution nodenext <file>.ts

The keyed methods are exercised against a local mock server (paths, `x-api-key`, body fields,
idempotency replay, 429 retry, `SIMULATION_REVERTED` mapping, polling, SSE termination). Live relay
endpoints are not called — they need an account key.
