#!/usr/bin/env node
// Tronergy price MCP server — stdio transport, zero dependencies (Node >= 18).
// Reads the public, keyless Tronergy price API and exposes it as MCP tools.
// Usage: node tronergy-mcp.mjs
// Docs: https://vladyslav-prytula.github.io/tronergy-energy-price/mcp-server.html

const API = "https://apiv2.tronergy.io/api/relayer_tron/public";
const BURN_SUN_PER_ENERGY = 100; // TRON burns 100 SUN per energy unit
const ENERGY_EXISTING = 65000;   // USDT-TRC20 transfer to an address that already holds USDT
const ENERGY_NEW = 131000;       // USDT-TRC20 transfer to an address that holds no USDT
const PROTOCOL_VERSION = "2024-11-05";

async function getJson(url) {
  const res = await fetch(url, { headers: { accept: "application/json" } });
  if (!res.ok) throw new Error(`upstream ${res.status} for ${url}`);
  const body = await res.json();
  if (body && body.ok === false) throw new Error(String(body.error || "upstream error"));
  return body;
}

const MIN_ENERGY = 32000; // the smallest order; the API bills less than this as 32,000
const MAX_ENERGY = 6500000; // the most the public rate endpoint quotes at once
const MAX_TRANSFERS = 10000;

// Refuses a wrong value instead of guessing, so that nobody gets a price for something they did not ask for.
function wholeNumber(args, name, fallback, min, max) {
  const value = args?.[name];
  if (value === undefined) return fallback;
  if (typeof value !== "number" || !Number.isInteger(value) || value < min || value > max) {
    throw new Error(`${name} must be a whole number from ${min} to ${max}`);
  }
  return value;
}

function refuseUnknown(args, tool) {
  if (args === null || typeof args !== "object" || Array.isArray(args)) throw new Error("arguments must be an object");
  const known = Object.keys(tool.inputSchema.properties);
  const unknown = Object.keys(args).filter((key) => !known.includes(key));
  if (unknown.length) throw new Error(`unknown argument: ${unknown.join(", ")}. Allowed: ${known.join(", ")}`);
}

function burnTrx(energy) {
  return (energy * BURN_SUN_PER_ENERGY) / 1e6;
}

async function rate(energy) {
  return getJson(`${API}/rate?energy=${energy}`);
}

async function history(hours, energy) {
  return getJson(`${API}/price-history?hours=${hours}&energy=${energy}`);
}

async function toolGetPrice(args) {
  const energy = wholeNumber(args, "energy", ENERGY_EXISTING, MIN_ENERGY, MAX_ENERGY);
  const r = await rate(energy);
  const burn = burnTrx(energy);
  const price = Number(r.priceTrx);
  const savingsPct = Math.round((1 - price / burn) * 1000) / 10;
  return {
    energy,
    priceTrx: price,
    sunPerEnergy: r.sunPerEnergy,
    burnTrx: burn,
    savingsVsBurnPct: savingsPct,
    quotedAt: r.quotedAt,
    source: "Tronergy public rate API (no key)",
  };
}

async function toolPriceHistory(args) {
  const energy = wholeNumber(args, "energy", ENERGY_EXISTING, MIN_ENERGY, MAX_ENERGY);
  const hours = wholeNumber(args, "hours", 24, 1, 168);
  const h = await history(hours, energy);
  // basis=quote only: a `carried` point repeats the previous quote and is not an
  // observation for that hour, so including it skews averages toward the old price.
  const pts = (h.points || []).filter((p) => (p.basis || "quote") === "quote" && p.priceTrx != null)
    .map((p) => ({ time: p.time, priceTrx: p.priceTrx, sunPerEnergy: p.sunPerEnergy }));
  if (!pts.length) throw new Error("no history points returned");
  const prices = pts.map((p) => Number(p.priceTrx));
  const min = Math.min(...prices), max = Math.max(...prices);
  const avg = Math.round((prices.reduce((a, b) => a + b, 0) / prices.length) * 10000) / 10000;
  const atMin = pts.find((p) => Number(p.priceTrx) === min);
  const atMax = pts.find((p) => Number(p.priceTrx) === max);
  return {
    energy,
    hours,
    window: h.window,
    points: pts.length,
    latest: h.latest,
    minTrx: min, minAt: atMin?.time,
    maxTrx: max, maxAt: atMax?.time,
    avgTrx: avg,
    burnTrx: burnTrx(energy),
    source: "Tronergy public price-history API (no key)",
  };
}

async function toolCheapestHours(args) {
  const energy = wholeNumber(args, "energy", ENERGY_EXISTING, MIN_ENERGY, MAX_ENERGY);
  const hours = wholeNumber(args, "hours", 168, 24, 168);
  const h = await history(hours, energy);
  const byHour = new Map();
  for (const p of h.points || []) {
    if (p.priceTrx == null || (p.basis || "quote") !== "quote") continue;
    const hr = new Date(p.time).getUTCHours();
    if (!byHour.has(hr)) byHour.set(hr, []);
    byHour.get(hr).push(Number(p.priceTrx));
  }
  const rows = [...byHour.entries()]
    .map(([hour, arr]) => ({
      utcHour: String(hour).padStart(2, "0") + ":00",
      avgTrx: Math.round((arr.reduce((a, b) => a + b, 0) / arr.length) * 10000) / 10000,
      samples: arr.length,
    }))
    .filter((r) => r.samples > 0)
    .sort((a, b) => a.avgTrx - b.avgTrx);
  // cheapest contiguous 2-hour UTC window by average
  let best = null;
  for (const r of rows) {
    const hr = parseInt(r.utcHour, 10);
    const next = rows.find((x) => parseInt(x.utcHour, 10) === (hr + 1) % 24);
    if (!next) continue;
    const avg = Math.round(((r.avgTrx + next.avgTrx) / 2) * 10000) / 10000;
    if (!best || avg < best.avgTrx) best = { window: `${r.utcHour}-${String((hr + 2) % 24).padStart(2, "0")}:00 UTC`, avgTrx: avg };
  }
  return {
    energy,
    hours,
    cheapestHourUtc: rows[0],
    cheapest2hWindow: best,
    dearestHourUtc: rows[rows.length - 1],
    hourlyAverages: rows,
    source: "Tronergy public price-history API, hourly UTC averages",
  };
}

async function toolEstimateCost(args) {
  const transfers = wholeNumber(args, "transfers", 1, 1, MAX_TRANSFERS);
  const newAddresses = wholeNumber(args, "newAddresses", 0, 0, transfers);
  const existing = transfers - newAddresses;
  const energy = existing * ENERGY_EXISTING + newAddresses * ENERGY_NEW;
  // The public rate endpoint quotes up to 6,500,000 energy; larger totals are priced in parts.
  let rent = 0;
  const chunks = [];
  // Equal parts, so that no small rest is left that the endpoint refuses or bills as a minimum order.
  const parts = Math.ceil(energy / (MAX_ENERGY - 100000));
  const part = Math.floor(energy / parts / 1000) * 1000;
  for (let index = 0; index < parts; index++) {
    const e = index === parts - 1 ? energy - part * (parts - 1) : part;
    const r = await rate(e);
    rent += Number(r.priceTrx);
    chunks.push({ energy: e, priceTrx: Number(r.priceTrx), sunPerEnergy: r.sunPerEnergy });
  }
  rent = Math.round(rent * 10000) / 10000;
  const burn = burnTrx(energy);
  return {
    transfers, newAddresses, energy,
    rentTrx: rent,
    burnTrx: burn,
    savedTrx: Math.round((burn - rent) * 10000) / 10000,
    savedPct: Math.round((1 - rent / burn) * 1000) / 10,
    perTransferSun: Math.round((rent * 1e6 / energy) * 100) / 100,
    chunks: chunks.length > 1 ? chunks : undefined,
    note: "rent = Tronergy public rate for the total energy (up to 6,500,000 energy per request); burn = TRON network cost at 100 SUN/energy. Excludes bandwidth and activation fees.",
    source: "Tronergy public rate API (no key)",
  };
}

const TOOLS = [
  {
    name: "get_energy_price",
    description: "Get the live Tronergy price for TRON energy (default 65,000 energy = one USDT-TRC20 transfer) in TRX and SUN, with the comparison against burning TRX on the network.",
    inputSchema: {
      type: "object",
      properties: {
        energy: { type: "integer", minimum: MIN_ENERGY, maximum: MAX_ENERGY, description: "Energy units. 65000 for a USDT transfer to an existing holder, 131000 for a new holder." },
      },
      additionalProperties: false,
    },
  },
  {
    name: "get_price_history",
    description: "Summarise TRON energy price history: min, max, average, when the min and max occurred, for up to 168 hourly points.",
    inputSchema: {
      type: "object",
      properties: {
        hours: { type: "integer", minimum: 1, maximum: 168, description: "How many hourly points to summarise (1-168, default 24)." },
        energy: { type: "integer", minimum: MIN_ENERGY, maximum: MAX_ENERGY, description: "Energy units (default 65000)." },
      },
      additionalProperties: false,
    },
  },
  {
    name: "get_cheapest_hours",
    description: "Find which UTC hours of the day are cheapest for TRON energy, with the average price per hour and the cheapest contiguous 2-hour window.",
    inputSchema: {
      type: "object",
      properties: {
        hours: { type: "integer", minimum: 24, maximum: 168, description: "History window in hours (24-168, default 168)." },
        energy: { type: "integer", minimum: MIN_ENERGY, maximum: MAX_ENERGY, description: "Energy units (default 65000)." },
      },
      additionalProperties: false,
    },
  },
  {
    name: "estimate_transfer_cost",
    description: "Estimate the cost of sending N USDT-TRC20 transfers: total energy, Tronergy rental price now, TRON burn cost, and savings.",
    inputSchema: {
      type: "object",
      properties: {
        transfers: { type: "integer", minimum: 1, maximum: MAX_TRANSFERS, description: "Number of USDT-TRC20 transfers (default 1)." },
        newAddresses: { type: "integer", minimum: 0, maximum: MAX_TRANSFERS, description: "How many of those go to addresses that hold no USDT (131,000 energy each instead of 65,000)." },
      },
      additionalProperties: false,
    },
  },
];

const HANDLERS = {
  get_energy_price: toolGetPrice,
  get_price_history: toolPriceHistory,
  get_cheapest_hours: toolCheapestHours,
  estimate_transfer_cost: toolEstimateCost,
};

function send(msg) {
  process.stdout.write(JSON.stringify(msg) + "\n");
}

async function handle(msg) {
  const { id, method, params } = msg || {};
  if (id === undefined && method && method.startsWith("notifications/")) return; // no response for notifications
  try {
    if (method === "initialize") {
      send({
        jsonrpc: "2.0", id,
        result: {
          protocolVersion: PROTOCOL_VERSION,
          capabilities: { tools: {} },
          serverInfo: { name: "tronergy-price", version: "1.2.0" },
        },
      });
      return;
    }
    if (method === "ping") { send({ jsonrpc: "2.0", id, result: {} }); return; }
    if (method === "tools/list") { send({ jsonrpc: "2.0", id, result: { tools: TOOLS } }); return; }
    if (method === "tools/call") {
      const name = params?.name;
      const fn = HANDLERS[name];
      if (!fn) {
        send({ jsonrpc: "2.0", id, error: { code: -32602, message: `unknown tool: ${name}` } });
        return;
      }
      try {
        const args = params?.arguments ?? {};
        refuseUnknown(args, TOOLS.find((tool) => tool.name === name));
        const out = await fn(args);
        send({ jsonrpc: "2.0", id, result: { content: [{ type: "text", text: JSON.stringify(out, null, 2) }], isError: false } });
      } catch (e) {
        send({ jsonrpc: "2.0", id, result: { content: [{ type: "text", text: `Error: ${e.message}` }], isError: true } });
      }
      return;
    }
    if (id !== undefined) send({ jsonrpc: "2.0", id, error: { code: -32601, message: `method not found: ${method}` } });
  } catch (e) {
    if (id !== undefined) send({ jsonrpc: "2.0", id, error: { code: -32603, message: String(e.message || e) } });
  }
}

let buf = "";
process.stdin.setEncoding("utf8");
process.stdin.on("data", (chunk) => {
  buf += chunk;
  let idx;
  while ((idx = buf.indexOf("\n")) >= 0) {
    const line = buf.slice(0, idx).trim();
    buf = buf.slice(idx + 1);
    if (!line) continue;
    let msg;
    try { msg = JSON.parse(line); } catch { send({ jsonrpc: "2.0", id: null, error: { code: -32700, message: "parse error" } }); continue; }
    handle(msg);
  }
});
