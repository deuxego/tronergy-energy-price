import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { after, before, test } from "node:test";

let server, lines, nextId = 0;
const waiting = new Map();

before(() => {
  server = spawn(process.execPath, [fileURLToPath(new URL("../tronergy-mcp.mjs", import.meta.url))], { stdio: ["pipe", "pipe", "inherit"] });
  lines = createInterface({ input: server.stdout });
  lines.on("line", (line) => { const answer = JSON.parse(line); waiting.get(answer.id)?.(answer); });
});
after(() => server.kill());

function ask(method, params) {
  const id = ++nextId;
  return new Promise((resolve) => { waiting.set(id, resolve); server.stdin.write(JSON.stringify({ jsonrpc: "2.0", id, method, params }) + "\n"); });
}
const call = async (name, args) => (await ask("tools/call", { name, arguments: args })).result;

const refused = [
  ["get_energy_price", { energy: -5 }], ["get_energy_price", { energy: 0 }], ["get_energy_price", { energy: 31999 }], ["get_energy_price", { energy: 65000.5 }],
  ["get_energy_price", { energy: "65000" }], ["get_energy_price", { energy: null }], ["get_energy_price", { energy: 6500001 }],
  ["get_energy_price", { amount: 65000 }], ["get_energy_price", [65000]],
  ["get_price_history", { hours: 0 }], ["get_price_history", { hours: 169 }],
  ["get_cheapest_hours", { hours: 23 }],
  ["estimate_transfer_cost", { transfers: "abc" }], ["estimate_transfer_cost", { transfers: 0 }],
  ["estimate_transfer_cost", { transfers: 2, newAddresses: 5 }], ["estimate_transfer_cost", { transfers: 10001 }],
];
for (const [name, args] of refused) {
  test(`${name} refuses ${JSON.stringify(args)}`, async () => {
    const result = await call(name, args);
    assert.equal(result.isError, true);
    assert.doesNotMatch(result.content[0].text, /priceTrx|rentTrx/);
  });
}

test("live answers keep the values that were asked for", async () => {
  const [price, plain, cost, history, hours] = await Promise.all([
    call("get_energy_price", { energy: 131000 }), call("get_energy_price", {}),
    call("estimate_transfer_cost", { transfers: 200, newAddresses: 50 }),
    call("get_price_history", { hours: 24 }), call("get_cheapest_hours", {}),
  ]).then((all) => all.map((result) => { assert.equal(result.isError, false, result.content[0].text); return JSON.parse(result.content[0].text); }));
  assert.equal(price.energy, 131000);
  assert.equal(price.burnTrx, 13.1);
  assert.equal(plain.energy, 65000);
  assert.equal(cost.energy, 150 * 65000 + 50 * 131000);
  assert.equal(cost.chunks.reduce((sum, chunk) => sum + chunk.energy, 0), cost.energy);
  assert.equal(history.hours, 24);
  assert.equal(hours.hours, 168);
});

test("a large batch is priced in equal parts", async () => {
  const result = await call("estimate_transfer_cost", { transfers: 101 });
  assert.equal(result.isError, false, result.content[0].text);
  const cost = JSON.parse(result.content[0].text);
  assert.deepEqual(cost.chunks.map((chunk) => chunk.energy), [3282000, 3283000]);
});

test("every tool lists strict limits", async () => {
  const { tools } = (await ask("tools/list")).result;
  assert.equal(tools.length, 4);
  for (const tool of tools) assert.equal(tool.inputSchema.additionalProperties, false);
});
