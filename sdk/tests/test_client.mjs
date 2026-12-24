// Tests for sdk/tronergy.mjs — zero dependencies, Node 18+.
//
// Run:  node --test sdk/tests/test_client.mjs        (from the repo root)
//
// * LivePrice tests  — call the real public endpoints (skipped when offline).
// * MockRelay tests  — run every keyed method against a local HTTP server that mirrors the
//                      documented paths, headers and body fields. No account key is needed and
//                      nothing is sent to the real relay API.

import test from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import { Tronergy, TronergyError, FINAL_STATUSES } from "../tronergy.mjs";

const LOG = [];
let state;

function resetState() {
  state = { polls: 0, rate429: 1, seen: new Map(), opN: 0 };
  LOG.length = 0;
}

function send(res, code, obj, extra = {}) {
  const body = JSON.stringify(obj);
  res.writeHead(code, { "content-type": "application/json", "content-length": Buffer.byteLength(body), ...extra });
  res.end(body);
}

function record(req, body) {
  LOG.push({
    method: req.method,
    path: req.url,
    key: req.headers["x-api-key"] ?? null,
    contentType: req.headers["content-type"] ?? null,
    accept: req.headers.accept ?? null,
    body,
  });
}

const server = http.createServer(async (req, res) => {
  const chunks = [];
  for await (const c of req) chunks.push(c);
  const text = Buffer.concat(chunks).toString("utf8");
  const body = text ? JSON.parse(text) : null;
  record(req, body);
  const path = req.url.split("?")[0];

  if (path === "/api/chain_relayers/portal/providers") {
    return send(res, 200, { ok: true, providers: [{ providerKey: "tron", modes: [{ chain: "tron", mode: "delegate_energy" }] }] });
  }
  if (path === "/api/gas_tank/portal/balance") {
    return send(res, 200, { ok: true, chain: "tron", environment: "live", currency: "TRX", available: "125.5", inflight: "2.95", total: "128.45" });
  }
  if (path === "/api/chain_relayers/portal/operations") {
    return send(res, 200, { ok: true, items: [], page: 2, pageSize: 50 });
  }
  if (path.includes("/operations/")) {
    state.polls += 1;
    const done = state.polls >= 2;
    return send(res, 200, { ok: true, operation: { id: path.split("/").pop(), status: done ? "completed" : "pending", txId: done ? "abc" : null } });
  }
  if (path === "/api/chain_relayers/portal/estimate") {
    return send(res, 200, { ok: true, mode: body.mode, quoteId: "q-1", quoteExpiresAt: "2026-12-19T22:00:30Z" });
  }
  if (path === "/api/chain_relayers/portal/batch") {
    return send(res, 202, { ok: true, batchId: "b-1", status: "queued" });
  }
  if (path.startsWith("/api/chain_relayers/portal/batch/") && path.endsWith("/retry")) {
    return send(res, 200, { ok: true, batchId: "b-1", status: "retrying" });
  }
  if (path.startsWith("/api/chain_relayers/portal/batch/")) {
    return send(res, 200, { ok: true, batchId: "b-1", status: "completed", items: [] });
  }
  if (path === "/api/chain_relayers/portal/execute") {
    if (body?.priority === "limited" && state.rate429 > 0) {
      state.rate429 -= 1;
      return send(res, 429, { error: "RATE_LIMITED", message: "slow down" }, { "retry-after": "0" });
    }
    if (body?.payload?.simulate_revert || body?.payload?.signed_tx?.simulate_revert) {
      return send(res, 422, { error: "SIMULATION_REVERTED", message: "simulation failed", hint: "check token balance", details: { reason: "REVERT" } });
    }
    const key = body.idempotencyKey;
    if (state.seen.has(key)) return send(res, 200, { ok: true, operationId: state.seen.get(key), status: "pending", replayed: true });
    state.opN += 1;
    const id = `op-${state.opN}`;
    state.seen.set(key, id);
    return send(res, 202, { ok: true, operationId: id, status: "pending" });
  }
  if (path === "/api/chain_relayers/portal/stream") {
    res.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-cache" });
    res.write(":heartbeat\n\n");
    res.write(`data: ${JSON.stringify({ id: "chain_relayers.operation.progressed", payload: { operationId: "abc", status: "executing" }, timestamp: 1 })}\n\n`);
    res.write(`data: ${JSON.stringify({ id: "chain_relayers.operation.completed", payload: { operationId: "abc", status: "completed", txHash: "deadbeef" }, timestamp: 2 })}\n\n`);
    res.write(`data: ${JSON.stringify({ id: "chain_relayers.operation.progressed", payload: { operationId: "abc", status: "late" }, timestamp: 3 })}\n\n`);
    return res.end();
  }
  send(res, 404, { error: "NOT_FOUND" });
});

let baseUrl;
test.before(async () => {
  resetState();
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  baseUrl = `http://127.0.0.1:${server.address().port}`;
});
test.after(() => server.close());

function mock(apiKey = "omk_test.key") {
  return new Tronergy({ apiKey, baseUrl, maxRetries: 2 });
}
function last(predicate) {
  const hits = LOG.filter(predicate);
  assert.ok(hits.length > 0, "expected a logged request");
  return hits[hits.length - 1];
}

// ---------------------------------------------------------------- live (public, keyless)

test("live: price() returns a keyless quote", async () => {
  const tg = new Tronergy();
  const r = await tg.price(65000);
  assert.equal(r.ok, true);
  assert.equal(r.energy, 65000);
  assert.ok(Number(r.priceTrx) > 0 && Number(r.priceTrx) < 10, `unexpected priceTrx ${r.priceTrx}`);
  assert.ok(Number(r.sunPerEnergy) > 0);
  assert.match(r.quotedAt, /^\d{4}-\d{2}-\d{2}T/);
});

test("live: cheapestHours() finds the cheap and dear hours of 168h", async () => {
  const tg = new Tronergy();
  const c = await tg.cheapestHours(168, 65000);
  assert.equal(c.hourly.length, 24);
  assert.ok(c.cheapest_hour.avg_trx < c.dearest_hour.avg_trx);
  assert.ok(c.cheapest_window.from_utc.endsWith(":00"));
  assert.equal(c.cheapest_window.to_utc, `${String((c.hourly.find((h) => h.utc_hour === Number(c.cheapest_window.from_utc.slice(0, 2))).utc_hour + 2) % 24).padStart(2, "0")}:00`);
});

// ---------------------------------------------------------------- keyed paths against the mock

test("keyed call without apiKey throws MISSING_API_KEY before any request", async () => {
  const tg = new Tronergy({ baseUrl });
  const before = LOG.length;
  await assert.rejects(() => tg.modes(), (e) => e instanceof TronergyError && e.code === "MISSING_API_KEY" && e.status === 0);
  assert.equal(LOG.length, before);
});

test("delegateEnergy() posts the documented body and headers", async () => {
  resetState();
  const tg = mock();
  const r = await tg.delegateEnergy("TJRabPrwbZy45sbavfcjinPJC18kjpRTv8", 65000);
  assert.equal(r.ok, true);
  assert.equal(r.operationId, "op-1");
  const req = last((x) => x.path === "/api/chain_relayers/portal/execute");
  assert.equal(req.method, "POST");
  assert.equal(req.key, "omk_test.key");
  assert.equal(req.contentType, "application/json");
  assert.equal(req.body.chain, "tron");
  assert.equal(req.body.mode, "delegate_energy");
  assert.equal(req.body.environment, "live");
  assert.deepEqual(req.body.payload, { target_address: "TJRabPrwbZy45sbavfcjinPJC18kjpRTv8", energy_amount: 65000, duration_seconds: 3600 });
  assert.match(req.body.idempotencyKey, /^[0-9a-f-]{36}$/);
  assert.equal("sync" in req.body, false); // optional fields are omitted, not null
  assert.equal("quoteId" in req.body, false);
});

test("default request bodies use live and never sandbox", async () => {
  resetState();
  const tg = mock();
  const payload = { target_address: "T", energy_amount: 65000, duration_seconds: 3600 };
  await tg.estimate("delegate_energy", payload);
  await tg.execute("delegate_energy", payload);
  await tg.delegateEnergy("T", 65000);
  await tg.sponsoredBroadcast({ txID: "x" });
  await tg.submitBatch("delegate_energy", [{ payload }]);
  assert.equal(LOG.length, 5);
  for (const req of LOG) {
    assert.equal(req.body.environment, "live", req.path);
    assert.equal(JSON.stringify(req.body).includes("sandbox"), false, req.path);
  }
});

test("reusing an idempotencyKey replays the same operation (200)", async () => {
  resetState();
  const tg = mock();
  const a = await tg.delegateEnergy("TJRabPrwbZy45sbavfcjinPJC18kjpRTv8", 65000, { idempotencyKey: "fixed-key-1" });
  const b = await tg.delegateEnergy("TJRabPrwbZy45sbavfcjinPJC18kjpRTv8", 65000, { idempotencyKey: "fixed-key-1" });
  assert.equal(a.operationId, "op-1");
  assert.equal(b.operationId, "op-1");
  assert.equal(b.replayed, true);
  assert.equal(LOG.filter((x) => x.path === "/api/chain_relayers/portal/execute").length, 2);
});

test("429 on a relay is retried and succeeds", async () => {
  resetState();
  const tg = mock();
  const r = await tg.execute("delegate_energy", { target_address: "T", energy_amount: 65000, duration_seconds: 3600 }, { priority: "limited" });
  assert.equal(r.ok, true);
  const reqs = LOG.filter((x) => x.path === "/api/chain_relayers/portal/execute");
  assert.equal(reqs.length, 2);
  assert.equal(reqs[0].body.idempotencyKey, reqs[1].body.idempotencyKey); // same key on retry = same relay
});

test("SIMULATION_REVERTED maps to TronergyError with status, code, hint, details", async () => {
  resetState();
  const tg = mock();
  await assert.rejects(
    () => tg.sponsoredBroadcast({ simulate_revert: true }),
    (e) => {
      assert.ok(e instanceof TronergyError);
      assert.equal(e.status, 422);
      assert.equal(e.code, "SIMULATION_REVERTED");
      assert.equal(e.hint, "check token balance");
      assert.deepEqual(e.details, { reason: "REVERT" });
      return true;
    },
  );
});

test("estimate() sends quote-safe body (no idempotencyKey)", async () => {
  resetState();
  const tg = mock();
  const r = await tg.estimate("delegate_energy", { target_address: "T", energy_amount: 65000, duration_seconds: 3600 }, "live");
  assert.equal(r.quoteId, "q-1");
  const req = last((x) => x.path === "/api/chain_relayers/portal/estimate");
  assert.deepEqual(req.body, { chain: "tron", mode: "delegate_energy", payload: { target_address: "T", energy_amount: 65000, duration_seconds: 3600 }, environment: "live" });
});

test("wait() polls until the operation is final", async () => {
  resetState();
  const tg = mock();
  const op = await tg.wait("op-9", { intervalMs: 10, timeoutMs: 2000 });
  assert.equal(op.status, "completed");
  assert.equal(state.polls, 2);
  assert.ok(FINAL_STATUSES.has(op.status));
});

test("submitBatch / getBatch / retryBatch hit documented paths", async () => {
  resetState();
  const tg = mock();
  const b = await tg.submitBatch("delegate_energy", [{ target_address: "T", energy_amount: 65000, duration_seconds: 3600 }], { environment: "live" });
  assert.equal(b.batchId, "b-1");
  const post = last((x) => x.path === "/api/chain_relayers/portal/batch");
  assert.equal(post.body.mode, "delegate_energy");
  assert.equal(post.body.environment, "live");
  assert.match(post.body.batchIdempotencyKey, /^[0-9a-f-]{36}$/);
  assert.equal(post.body.items.length, 1);

  const g = await tg.getBatch("b-1");
  assert.equal(g.status, "completed");
  const r = await tg.retryBatch("b-1");
  assert.equal(r.status, "retrying");
  assert.equal(last((x) => x.path === "/api/chain_relayers/portal/batch/b-1/retry").method, "POST");
});

test("listOperations() and balance() use documented query params", async () => {
  resetState();
  const tg = mock();
  await tg.listOperations({ page: 2, pageSize: 50, status: "completed", environment: "live", dateFrom: "2026-12-18T00:00:00Z" });
  const list = last((x) => x.path.startsWith("/api/chain_relayers/portal/operations?"));
  assert.match(list.path, /page=2/);
  assert.match(list.path, /pageSize=50/);
  assert.match(list.path, /dateFrom=2026-12-18T00%3A00%3A00Z/);
  assert.equal("mode" in Object.fromEntries(new URLSearchParams(list.path.split("?")[1])), false);

  const bal = await tg.balance("live");
  assert.equal(bal.total, "128.45");
  assert.match(last((x) => x.path.startsWith("/api/gas_tank/portal/balance")).path, /environment=live/);
});

test("modes() returns the provider list", async () => {
  resetState();
  const tg = mock();
  const r = await tg.modes();
  assert.equal(r.providers[0].providerKey, "tron");
  assert.equal(last((x) => x.path === "/api/chain_relayers/portal/providers").accept, "application/json");
});

test("stream() yields SSE events and stops after the final one", async () => {
  resetState();
  const tg = mock();
  const events = [];
  for await (const ev of tg.stream("abc", { timeoutMs: 5000 })) events.push(ev);
  assert.deepEqual(events.map((e) => e.payload.status), ["executing", "completed"]);
  assert.equal(events.length, 2);
  assert.equal(last((x) => x.path.startsWith("/api/chain_relayers/portal/stream")).accept, "text/event-stream");
  assert.match(last((x) => x.path.startsWith("/api/chain_relayers/portal/stream")).path, /operationId=abc/);
});
