# Tronergy one-file SDKs

> **Replaced.** New projects should use the [official packages](https://github.com/Tronergy/tronergy-packages#install) for TypeScript, Python, PHP and n8n. The one-file clients in this folder still work and stay here for existing users, but new features go into the packages.

## Move to the packages

| | One-file client | Official package |
|---|---|---|
| Python | 3.9 or newer, no dependencies | 3.9 or newer, installs its dependencies |
| Node.js | 18 or newer | 20.3 or newer |
| Rent energy | `delegate_energy`, `delegateEnergy` | `rent_energy`, `rentEnergy` |
| Relay a signed transaction | `sponsored_broadcast`, `sponsoredBroadcast` | `relay` |
| Build, sign and relay a USDT transfer | not included | `send_usdt`, `sendUsdt` |
| Read an operation | `get_operation`, `getOperation` | `operation` |
| Wait for the result | `wait` | `wait_for_operation`, `waitForOperation` |
| List operations, batches, relay modes | methods of the client | generated classes or functions, one per endpoint |
| Live status stream | `stream` | Node.js: `api.streamOperation`. Python: not included, use `wait_for_operation` |
| Rental time | `duration_seconds`, `durationSeconds` | `rent_energy` and `rentEnergy` always rent for 1 hour |
| Wait for the result in the same request | `sync` | not in `rent_energy`, `rentEnergy` or `relay`; see below |
| Cheapest hours | `cheapest_hours`, `cheapestHours` | not included; `price_history` and `priceHistory` return the prices to calculate it |

In Python both are imported as `tronergy`, and the package returns objects instead of dictionaries: `rate.price_trx`, not `rate["priceTrx"]`. Delete your copy of `tronergy.py` first, because Python would load that file instead of the package.

Changing only the method names is not enough:

- In Node.js, the constructor, `rentEnergy`, `estimate` and `execute` take one object instead of separate arguments. `relay` still takes the signed transaction first.
- In both languages, `operation(id)` returns the operation itself. The old `get_operation` and `getOperation` return it inside an `operation` field.
- The packages have no `environment` argument in Python, and you can leave it out in Node.js. Every request is live.
- In Python, `rent_energy(address, energy)`, `estimate(mode, payload)` and `execute(mode, payload)` still take separate arguments.

```js
import { Tronergy } from "tronergy";

const tg = new Tronergy({ apiKey: process.env.TRONERGY_API_KEY });

const quote = await tg.estimate({
  mode: "delegate_energy",
  payload: { target_address: address, energy_amount: 65000, duration_seconds: 3600 },
});
const rental = await tg.rentEnergy({ address, energy: 65000, quoteId: quote.quoteId });
console.log((await tg.waitForOperation(rental.operationId)).status);

// was: sponsoredBroadcast(signedTx, { sync: true })
const relay = await tg.execute({
  mode: "sponsored_broadcast",
  payload: { signed_tx: signedTx },
  sync: true,
});
console.log(relay.settled, relay.txHash);
```

```python
import os
from tronergy import Tronergy

tg = Tronergy(os.environ["TRONERGY_API_KEY"])

rental = tg.rent_energy(address, 65000)
print(tg.wait_for_operation(rental.operation_id).status)

relay = tg.relay(signed_tx)      # no sync argument: wait for the operation instead
print(tg.wait_for_operation(relay.operation_id).status)
```

# Python client (tronergy.py)

Single-file Python client for the Tronergy API (https://docs.tronergy.io). Standard library only —
no `pip install`, no dependencies. Python 3.9+.

    curl -O https://raw.githubusercontent.com/vladyslav-prytula/tronergy-energy-price/main/sdk/tronergy.py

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

# Node.js client (tronergy.mjs)

Single-file ESM client for the same API — Node 18+ (native `fetch`), no dependencies, no build step.
TypeScript declarations ship next to it in `tronergy.d.mts`; keep both files in the same folder.

    curl -O https://raw.githubusercontent.com/vladyslav-prytula/tronergy-energy-price/main/sdk/tronergy.mjs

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
