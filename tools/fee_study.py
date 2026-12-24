#!/usr/bin/env python3
"""Measure who pays the network fee for USDT transfers on TRON.

Reads whole blocks from a public TRON node and counts the transactions that call the
USDT contract directly. Python standard library only, no key needed.

  python3 tools/fee_study.py sample --count 2100 --window 201600
  python3 tools/fee_study.py summarize local/rows.json data/fee-study/2026-12 --count 2100 --window 201600
  python3 tools/fee_study.py check data/fee-study/2026-12/by-block.csv --blocks 20

`sample` takes one random block from every (window / count) blocks and writes local/rows.json.
That file holds wallet addresses. It stays on your computer: git ignores the folder.
`summarize` writes totals only. `check` reads some listed blocks again and compares the totals.
"""
import argparse, collections, concurrent.futures, csv, json, os, random, ssl, statistics, sys, time, urllib.request
from datetime import datetime, timezone

NODE = os.environ.get("TRON_NODE", "https://tron-rpc.publicnode.com")
USDT = "41a614f803b6fd780986a42c78ec9c7f77e6ded13c"
TRANSFER = "a9059cbb"
NEW_HOLDER_ENERGY = 100_000
PRICE_HISTORY = "https://apiv2.tronergy.io/api/relayer_tron/public/price-history?hours=168&energy=65000"
COUNT_FIELDS = ["calls", "transfers", "successful", "out_of_energy", "other_failed", "to_address_without_usdt",
                "burned_all", "burned_part", "burned_none", "paid_bandwidth", "paid_bandwidth_only"]
FIELDS = COUNT_FIELDS + ["energy_used", "trx_burned_for_energy", "trx_burned_for_bandwidth"]
CA = "/etc/ssl/cert.pem"
TLS = ssl.create_default_context(cafile=CA if os.path.exists(CA) else None)


def request(url, body=None):
    for attempt in range(5):
        try:
            data = None if body is None else json.dumps(body).encode()
            req = urllib.request.Request(url, data, {"Content-Type": "application/json", "User-Agent": "tron-fee-study/1.0"})
            with urllib.request.urlopen(req, timeout=30, context=TLS) as response:
                return json.load(response)
        except OSError as error:
            last = error
            time.sleep(1.5 * 2 ** attempt)
    raise last


def read_block(number):
    block = request(NODE + "/wallet/getblockbynum", {"num": number})
    if "block_header" not in block:
        raise ValueError(f"block {number} not returned")
    receipts = {r["id"]: r for r in request(NODE + "/wallet/gettransactioninfobyblocknum", {"num": number})}
    rows = []
    for tx in block.get("transactions", []):
        contract = tx["raw_data"]["contract"][0]
        value = contract["parameter"]["value"]
        if contract["type"] != "TriggerSmartContract" or value.get("contract_address") != USDT:
            continue
        if tx["txID"] not in receipts:
            raise ValueError(f"block {number}: receipt missing for {tx['txID']}")
        receipt = receipts[tx["txID"]].get("receipt", {})
        rows.append({"owner": value["owner_address"], "sel": value.get("data", "")[:8],
                     "energy_fee": receipt.get("energy_fee", 0), "net_fee": receipt.get("net_fee", 0),
                     "fee": receipts[tx["txID"]].get("fee"), "own": receipt.get("energy_usage", 0),
                     "total": receipt.get("energy_usage_total", 0), "res": receipt.get("result"),
                     "txid": tx["txID"], "block": number, "ts": block["block_header"]["raw_data"]["timestamp"]})
    return rows


def totals(rows):
    transfers = [r for r in rows if r["sel"] == TRANSFER]
    good = [r for r in transfers if r["res"] == "SUCCESS"]
    burned = [r for r in good if r["energy_fee"]]
    out = {
        "calls": len(rows), "transfers": len(transfers), "successful": len(good),
        "out_of_energy": sum(r["res"] == "OUT_OF_ENERGY" for r in transfers),
        "to_address_without_usdt": sum(r["total"] > NEW_HOLDER_ENERGY for r in good),
        "burned_all": sum(r["own"] == 0 for r in burned),
        "burned_part": sum(r["own"] > 0 for r in burned),
        "burned_none": len(good) - len(burned),
        "paid_bandwidth": sum(r["net_fee"] > 0 for r in good),
        "paid_bandwidth_only": sum(r["net_fee"] > 0 and not r["energy_fee"] for r in good),
        "energy_used": sum(r["total"] for r in rows),
        "trx_burned_for_energy": round(sum(r["energy_fee"] for r in rows) / 1e6, 6),
        "trx_burned_for_bandwidth": round(sum(r["net_fee"] for r in rows) / 1e6, 6),
    }
    out["other_failed"] = out["transfers"] - out["successful"] - out["out_of_energy"]
    return out


def interval(values):
    values = sorted(values)
    return [values[int(len(values) * 0.025)], values[int(len(values) * 0.975)]]


def summarize(rows, count, window, energy_price_sun=100):
    by_block = collections.defaultdict(list)
    for row in rows:
        by_block[row["block"]].append(row)
    blocks = [{"block": n, "time_utc": iso(r[0]["ts"]), **totals(r)} for n, r in sorted(by_block.items())]
    if len(blocks) > count:
        raise ValueError("more blocks in the rows than were read")
    total, scale = totals(rows), window / count
    padded = blocks + [dict.fromkeys(FIELDS, 0)] * (count - len(blocks))
    rng = random.Random(1)
    burn, share = [], []
    for _ in range(1000):
        pick = rng.choices(padded, k=count)
        burn.append(sum(b["trx_burned_for_energy"] for b in pick) * scale)
        successful = sum(b["successful"] for b in pick)
        if successful:
            share.append(sum(b["burned_all"] for b in pick) / successful)
    payers = collections.Counter()
    for row in rows:
        payers[row["owner"]] += row["energy_fee"]
    top, paid = sorted(payers.values(), reverse=True), sum(payers.values())
    sizes = [[r["total"] for r in rows if r["sel"] == TRANSFER and r["res"] == "SUCCESS" and (r["total"] > NEW_HOLDER_ENERGY) == new]
             for new in (False, True)]
    holder, new_holder = (int(statistics.median(size)) for size in sizes)
    summary = {
        "source": "TRON public node, direct calls to the USDT contract", "licence": "CC BY 4.0, credit Tronergy (https://tronergy.io)",
        "from_utc": blocks[0]["time_utc"], "to_utc": blocks[-1]["time_utc"],
        "first_block": blocks[0]["block"], "last_block": blocks[-1]["block"],
        "blocks_read": count, "blocks_with_usdt_calls": len(blocks), "blocks_in_window": window,
        "totals": total,
        "median_energy_to_holder": holder,
        "median_energy_to_address_without_usdt": new_holder,
        "successful_between_the_two_medians": sum(holder * 1.05 < r["total"] < new_holder * 0.95 for r in rows
                                                  if r["sel"] == TRANSFER and r["res"] == "SUCCESS"),
        "share_of_energy_burned": sum(r["energy_fee"] for r in rows) / energy_price_sun / total["energy_used"],
        "burned_all_share_95": interval(share),
        "window_burn_trx": total["trx_burned_for_energy"] * scale, "window_burn_trx_95": interval(burn),
        "top_10_payers_share": sum(top[:10]) / paid, "top_100_payers_share": sum(top[:100]) / paid,
    }
    hours = collections.defaultdict(list)
    for row in rows:
        hours[int(iso(row["ts"])[11:13])].append(row)
    days = collections.defaultdict(list)
    for row in rows:
        days[iso(row["ts"])[:10]].append(row)
    full_days = [totals(days[d]) for d in sorted(days)[1:-1]]
    shares = [d["paid_bandwidth"] / d["successful"] for d in full_days if d["successful"]]
    summary["paid_bandwidth_share_by_full_day"] = [min(shares), max(shares)] if shares else None
    return summary, blocks, [{"hour_utc": f"{h:02d}:00", **totals(hours[h])} for h in sorted(hours)]


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def tronergy_price(summary):
    quotes = [p for p in request(PRICE_HISTORY)["points"]
              if p.get("basis") == "quote" and summary["from_utc"][:13] <= p["time"][:13] <= summary["to_utc"][:13]]
    prices = [p["priceTrx"] for p in quotes]
    if len(prices) < 24:
        raise ValueError("the price history no longer covers this window")
    return {"energy": 65000, "from_utc": quotes[0]["time"], "to_utc": quotes[-1]["time"], "hourly_quotes": len(prices),
            "lowest_trx": min(prices), "median_trx": statistics.median(prices), "highest_trx": max(prices),
            "source": PRICE_HISTORY}


def network_prices():
    values = {p["key"]: p.get("value") for p in request(NODE + "/wallet/getchainparameters")["chainParameter"]}
    return {"read_at_utc": iso(time.time() * 1000), "energy_price_sun": values["getEnergyFee"],
            "bandwidth_price_sun_per_byte": values["getTransactionFee"], "source": "TRON chain parameters"}


def write_csv(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def saved(folder, name, build):
    path = os.path.join(folder, name)
    if not os.path.exists(path):
        value = build()
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(value, indent=2) + "\n")
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def command_sample(args):
    head = request(NODE + "/wallet/getnowblock", {})["block_header"]["raw_data"]["number"] - 20
    step = args.window // args.count
    numbers = [head - args.window + i * step + random.randrange(step) for i in range(args.count)]
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        rows = [row for block in pool.map(read_block, numbers) for row in block]
    os.makedirs("local", exist_ok=True)
    with open("local/rows.json", "w", encoding="utf-8") as handle:
        json.dump(rows, handle)
    print(f"read {len(numbers)} blocks, {len(rows)} USDT calls, wrote local/rows.json")


def command_summarize(args):
    with open(args.rows, encoding="utf-8") as handle:
        rows = json.load(handle)
    os.makedirs(args.out, exist_ok=True)
    energy_price = saved(args.out, "network.json", network_prices)["energy_price_sun"]
    summary, blocks, hours = summarize(rows, args.count, args.window, energy_price)
    saved(args.out, "tronergy-price.json", lambda: tronergy_price(summary))
    with open(os.path.join(args.out, "summary.json"), "w", encoding="utf-8") as handle:
        handle.write(json.dumps(summary, indent=2) + "\n")
    write_csv(os.path.join(args.out, "by-block.csv"), blocks)
    write_csv(os.path.join(args.out, "by-hour.csv"), hours)
    total = summary["totals"]
    good = total["successful"]
    write_csv(os.path.join(args.out, "by-result.csv"), [
        {"result": name, "transfers": total[name], "share_of_transfers": round(total[name] / total["transfers"], 5),
         "share_of_successful": round(total[name] / good, 5) if name.startswith("burned") else ""}
        for name in ("burned_none", "burned_part", "burned_all", "out_of_energy", "other_failed")])
    print(json.dumps(summary, indent=2))


def command_check(args):
    with open(args.csv, encoding="utf-8") as handle:
        listed = list(csv.DictReader(handle))
    wrong = 0
    for row in random.sample(listed, min(args.blocks, len(listed))):
        fresh = totals(read_block(int(row["block"])))
        different = [f for f in FIELDS if float(row[f]) != float(fresh[f])]
        wrong += bool(different)
        print(row["block"], "differs: " + ", ".join(different) if different else "same")
    sys.exit(1 if wrong else 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True)
    sample = commands.add_parser("sample")
    sample.set_defaults(run=command_sample)
    summary = commands.add_parser("summarize")
    summary.add_argument("rows")
    summary.add_argument("out")
    summary.set_defaults(run=command_summarize)
    for command in (sample, summary):
        command.add_argument("--count", type=int, default=2100)
        command.add_argument("--window", type=int, default=201600)
    check = commands.add_parser("check")
    check.add_argument("csv")
    check.add_argument("--blocks", type=int, default=20)
    check.set_defaults(run=command_check)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
