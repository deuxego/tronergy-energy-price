// Tronergy API client — single file, zero dependencies, Node 18+ (native fetch).
//
// Covers the Tronergy relay API (https://docs.tronergy.io):
//   * public pricing, no key:   price(), priceHistory(), cheapestHours()
//   * relays, x-api-key:        estimate(), execute(), delegateEnergy(),
//                               sponsoredBroadcast(), wait()
//   * operations and batches:   getOperation(), listOperations(),
//                               submitBatch(), getBatch(), retryBatch()
//   * account:                  balance(), modes()
//   * live status:              stream()   (Server-Sent Events, async iterator)
//
//   import { Tronergy, TronergyError } from "./tronergy.mjs";
//   const tg = new Tronergy("omk_1a2b3c4d.<secret>");
//   console.log((await tg.price()).priceTrx);            // keyless, live
//   const op = await tg.delegateEnergy("TJRabPrwbZy45sbavfcjinPJC18kjpRTv8", 65000);
//   console.log((await tg.wait(op.operationId)).status);
//
// Every method resolves to the parsed JSON body. Errors throw TronergyError with
// .status, .code (the API's `error` string), .message, .hint, .details, .body.
//
// Docs: https://docs.tronergy.io  ·  Source: https://github.com/deuxego/tronergy-energy-price/tree/main/sdk

export const VERSION = "1.0.0";
export const DEFAULT_BASE_URL = "https://apiv2.tronergy.io";

const PUBLIC_RATE = "/api/relayer_tron/public/rate";
const PUBLIC_HISTORY = "/api/relayer_tron/public/price-history";
const ESTIMATE = "/api/chain_relayers/portal/estimate";
const EXECUTE = "/api/chain_relayers/portal/execute";
const OPERATIONS = "/api/chain_relayers/portal/operations";
const BATCH = "/api/chain_relayers/portal/batch";
const STREAM = "/api/chain_relayers/portal/stream";
const MODES = "/api/chain_relayers/portal/providers";
const BALANCE = "/api/gas_tank/portal/balance";

export const FINAL_STATUSES = new Set(["completed", "failed", "voided", "expired"]);
export const MODES_LIST = ["delegate_energy", "sponsored_broadcast", "token_pay", "trx_fee_token_pay", "sunswap_swap"];

export class TronergyError extends Error {
  constructor(status, code, message = "", hint = null, details = null, body = null) {
    super(`[${status}] ${code}${message ? `: ${message}` : ""}${hint ? ` — ${hint}` : ""}`);
    this.name = "TronergyError";
    this.status = status;
    this.code = code;
    this.message = message || code;
    this.hint = hint;
    this.details = details;
    this.body = body;
  }
}

function clean(obj) {
  // Drop null/undefined so optional fields are simply omitted from the request body.
  const out = {};
  for (const [k, v] of Object.entries(obj)) if (v !== null && v !== undefined) out[k] = v;
  return out;
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function retryAfterMs(header, attempt) {
  if (header) {
    const n = Number(header);
    if (Number.isFinite(n)) return Math.max(0, Math.min(n, 30)) * 1000;
  }
  return 1000 * 2 ** attempt;
}

export class Tronergy {
  /**
   * @param {string|{apiKey?: string, baseUrl?: string, timeoutMs?: number, maxRetries?: number, userAgent?: string}} [apiKeyOrOptions]
   */
  constructor(apiKeyOrOptions = {}) {
    const opts = typeof apiKeyOrOptions === "string" ? { apiKey: apiKeyOrOptions } : apiKeyOrOptions;
    this.apiKey = opts.apiKey ?? null;
    this.baseUrl = String(opts.baseUrl ?? DEFAULT_BASE_URL).replace(/\/+$/, "");
    this.timeoutMs = opts.timeoutMs ?? 30000;
    this.maxRetries = opts.maxRetries ?? 2;
    this.userAgent = opts.userAgent ?? `tronergy-node/${VERSION}`;
  }

  // ---------------------------------------------------------------- transport

  _headers(auth, jsonBody) {
    const h = { accept: "application/json", "user-agent": this.userAgent };
    if (jsonBody) h["content-type"] = "application/json";
    if (auth) {
      if (!this.apiKey) {
        throw new TronergyError(0, "MISSING_API_KEY", "This call needs an API key. Create one at tronergy.io and pass it to new Tronergy('omk_...').");
      }
      h["x-api-key"] = this.apiKey;
    }
    return h;
  }

  _url(path, params) {
    const url = new URL(this.baseUrl + path);
    if (params) {
      for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined) url.searchParams.set(k, String(v));
    }
    return url.toString();
  }

  async _request(method, path, { params, body, auth = true, idempotent = false } = {}) {
    const url = this._url(path, params);
    const headers = this._headers(auth, body !== undefined);
    const payload = body !== undefined ? JSON.stringify(body) : undefined;
    let attempt = 0;
    for (;;) {
      let res;
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), this.timeoutMs);
      try {
        res = await fetch(url, { method, headers, body: payload, signal: controller.signal });
      } catch (err) {
        clearTimeout(timer);
        // Network-level failure: retry only reads or idempotent writes.
        if (attempt < this.maxRetries && (method === "GET" || idempotent)) {
          await sleep(1000 * (1 + attempt));
          attempt += 1;
          continue;
        }
        throw new TronergyError(0, "NETWORK_ERROR", err?.message || String(err));
      }
      clearTimeout(timer);

      const text = await res.text();
      let json;
      try {
        json = text ? JSON.parse(text) : {};
      } catch {
        json = { error: `HTTP_${res.status}`, message: text.slice(0, 200) };
      }

      if (res.ok) return json;

      // 429 means the request was rejected before doing anything, so any method may retry.
      // 5xx retries only for GET, or for POSTs that carry an idempotency key.
      const retryable = res.status === 429 || (res.status >= 500 && (method === "GET" || idempotent));
      if (retryable && attempt < this.maxRetries) {
        await sleep(retryAfterMs(res.headers.get("retry-after"), attempt));
        attempt += 1;
        continue;
      }
      throw new TronergyError(
        res.status,
        json.error || json.code || `HTTP_${res.status}`,
        json.message || "",
        json.hint ?? null,
        json.details ?? null,
        json,
      );
    }
  }

  // ---------------------------------------------------------------- public pricing (no key)

  /** Live price for `energy` units. Keyless. e.g. (await price()).priceTrx -> "1.485299". */
  price(energy = 65000) {
    return this._request("GET", PUBLIC_RATE, { params: { energy }, auth: false });
  }

  /** Hourly price points for the last `hours` (1-168). Keyless. */
  priceHistory(hours = 48, energy = 65000) {
    return this._request("GET", PUBLIC_HISTORY, { params: { hours, energy }, auth: false });
  }

  /** Summarise priceHistory: average per UTC hour, cheapest 2-hour window, dearest hour. */
  async cheapestHours(hours = 168, energy = 65000) {
    const hist = await this.priceHistory(hours, energy);
    const buckets = new Map();
    for (const p of hist.points || []) {
      if (p.priceTrx === null || p.priceTrx === undefined) continue;
      if ((p.basis || "quote") !== "quote") continue; // carried quote, not an observation
      const h = Number(String(p.time).slice(11, 13));
      if (!buckets.has(h)) buckets.set(h, []);
      buckets.get(h).push(Number(p.priceTrx));
    }
    const hourly = [...buckets.keys()].sort((a, b) => a - b).map((h) => {
      const v = buckets.get(h);
      return { utc_hour: h, avg_trx: Number((v.reduce((a, b) => a + b, 0) / v.length).toFixed(6)), points: v.length };
    });
    if (!hourly.length) return { hourly: [], cheapest_hour: null, cheapest_window: null, dearest_hour: null };

    const cheapest = hourly.reduce((a, b) => (b.avg_trx < a.avg_trx ? b : a));
    const dearest = hourly.reduce((a, b) => (b.avg_trx > a.avg_trx ? b : a));
    const byHour = new Map(hourly.map((x) => [x.utc_hour, x.avg_trx]));
    const windows = [];
    for (const h of [...byHour.keys()].sort((a, b) => a - b)) {
      const next = (h + 1) % 24;
      if (byHour.has(next)) {
        windows.push({
          from_utc: `${String(h).padStart(2, "0")}:00`,
          to_utc: `${String((h + 2) % 24).padStart(2, "0")}:00`,
          avg_trx: Number(((byHour.get(h) + byHour.get(next)) / 2).toFixed(6)),
        });
      }
    }
    const window = windows.length ? windows.reduce((a, b) => (b.avg_trx < a.avg_trx ? b : a)) : null;
    return { energy, hours, hourly, cheapest_hour: cheapest, cheapest_window: window, dearest_hour: dearest };
  }

  // ---------------------------------------------------------------- relays (key required)

  /** Chains and relay modes enabled for your account. */
  modes() {
    return this._request("GET", MODES);
  }

  /**
   * Quote a relay without submitting it. For delegate_energy the response may include
   * quoteId + quoteExpiresAt (about 30 s) which execute() accepts to lock the price.
   */
  estimate(mode = "delegate_energy", payload = {}, environment = "sandbox") {
    return this._request("POST", ESTIMATE, { body: { chain: "tron", mode, payload, environment } });
  }

  /**
   * Submit a relay. `idempotencyKey` is generated once per relay if omitted; reuse it only to
   * retry the same relay. 202 = accepted, 200 = key already used (same operation).
   */
  execute(mode, payload, {
    environment = "sandbox",
    idempotencyKey = null,
    quoteId = null,
    userAddress = null,
    priority = null,
    sync = false,
    syncTimeoutMs = null,
  } = {}) {
    const body = clean({
      chain: "tron",
      mode,
      payload,
      idempotencyKey: idempotencyKey ?? crypto.randomUUID(),
      environment,
      quoteId,
      userAddress,
      priority,
      sync: sync ? true : null,
      syncTimeoutMs,
    });
    return this._request("POST", EXECUTE, { body, idempotent: true });
  }

  /** Rent `energyAmount` of energy to `targetAddress` for `durationSeconds` (3600 = 1h). */
  delegateEnergy(targetAddress, energyAmount, { environment = "sandbox", durationSeconds = 3600, ...kw } = {}) {
    return this.execute(
      "delegate_energy",
      { target_address: targetAddress, energy_amount: energyAmount, duration_seconds: durationSeconds },
      { environment, ...kw },
    );
  }

  /** Relay a user-signed transaction; Tronergy pays energy and bandwidth. */
  sponsoredBroadcast(signedTx, { environment = "sandbox", ...kw } = {}) {
    return this.execute("sponsored_broadcast", { signed_tx: signedTx }, { environment, ...kw });
  }

  /** Submit up to 25 items by default (account limit may be 100) of one mode. */
  submitBatch(mode, items, { environment = "sandbox", priority = null, batchIdempotencyKey = null } = {}) {
    const body = clean({
      chain: "tron",
      mode,
      environment,
      priority,
      batchIdempotencyKey: batchIdempotencyKey ?? crypto.randomUUID(),
      items,
    });
    return this._request("POST", BATCH, { body, idempotent: true });
  }

  getBatch(batchId) {
    return this._request("GET", `${BATCH}/${encodeURIComponent(batchId)}`);
  }

  /** Re-run items whose latest operation failed, expired or voided. Max 3 tries per item. */
  retryBatch(batchId) {
    return this._request("POST", `${BATCH}/${encodeURIComponent(batchId)}/retry`, { idempotent: true });
  }

  // ---------------------------------------------------------------- operations

  getOperation(operationId) {
    return this._request("GET", `${OPERATIONS}/${encodeURIComponent(operationId)}`);
  }

  listOperations({ page = 1, pageSize = 20, status = null, mode = null, environment = null, dateFrom = null, dateTo = null } = {}) {
    return this._request("GET", OPERATIONS, {
      params: { page, pageSize, status, mode, environment, dateFrom, dateTo },
    });
  }

  /** Poll until the operation is completed, failed, voided or expired. Resolves to the operation. */
  async wait(operationId, { timeoutMs = 120000, intervalMs = 2000 } = {}) {
    const deadline = Date.now() + timeoutMs;
    let delay = intervalMs;
    for (;;) {
      const { operation } = await this.getOperation(operationId);
      if (FINAL_STATUSES.has(operation.status)) return operation;
      if (Date.now() + delay > deadline) {
        throw new Error(`operation ${operationId} still ${operation.status} after ${timeoutMs}ms`);
      }
      await sleep(delay);
      delay = Math.min(delay * 1.5, 10000);
    }
  }

  /**
   * Async-iterate status events for one operation over Server-Sent Events. Stops after a final
   * event. Opens the stream, so read the operation once with getOperation() to catch up.
   *
   *   for await (const ev of tg.stream(op.operationId)) console.log(ev.status);
   */
  async *stream(operationId, { timeoutMs = 300000 } = {}) {
    if (!this.apiKey) throw new TronergyError(0, "MISSING_API_KEY", "This call needs an API key.");
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    const headers = { ...this._headers(true, false), accept: "text/event-stream" };
    try {
      const res = await fetch(this._url(STREAM, { operationId }), { headers, signal: controller.signal });
      if (!res.ok) {
        const text = await res.text();
        let json = {};
        try { json = text ? JSON.parse(text) : {}; } catch { json = { error: `HTTP_${res.status}`, message: text.slice(0, 200) }; }
        throw new TronergyError(res.status, json.error || json.code || `HTTP_${res.status}`, json.message || "", json.hint ?? null, json.details ?? null, json);
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let idx;
        while ((idx = buffer.indexOf("\n")) >= 0) {
          const line = buffer.slice(0, idx).trim();
          buffer = buffer.slice(idx + 1);
          if (!line.startsWith("data:")) continue; // ":heartbeat" comments and blank lines
          const event = JSON.parse(line.slice(5).trim());
          yield event;
          const status = String(event?.id ?? "").split(".").pop();
          if (FINAL_STATUSES.has(status)) {
            try { await reader.cancel(); } catch {}
            return;
          }
        }
      }
    } finally {
      clearTimeout(timer);
    }
  }

  // ---------------------------------------------------------------- account

  /** Prepaid balance: available, inflight, total in TRX decimal strings. */
  balance(environment = "live", chain = "tron") {
    return this._request("GET", BALANCE, { params: { chain, environment } });
  }
}

export default Tronergy;
