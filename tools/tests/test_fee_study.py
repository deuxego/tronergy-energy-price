"""Tests for tools/fee_study.py and the published study files. Run: python3 tools/tests/test_fee_study.py"""
import csv, glob, json, os, re, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import fee_study  # noqa: E402
import price_week  # noqa: E402


def call(owner="41aa", own=0, fee=0, total=64285, result="SUCCESS", sel="a9059cbb", block=1, ts=1797470046000, net=0):
    return {"owner": owner, "sel": sel, "energy_fee": fee, "net_fee": net, "own": own, "total": total, "res": result,
            "txid": "x", "block": block, "ts": ts}


class Totals(unittest.TestCase):
    def test_each_transfer_is_counted_once_by_how_it_paid(self):
        rows = [call(own=64285), call(fee=6428500), call(own=60000, fee=428500), call(fee=13028500, total=130285),
                call(fee=300, result="OUT_OF_ENERGY"), call(result="REVERT"), call(sel="095ea7b3", fee=1_000_000)]
        t = fee_study.totals(rows)
        self.assertEqual((t["calls"], t["transfers"], t["successful"]), (7, 6, 4))
        self.assertEqual((t["burned_none"], t["burned_part"], t["burned_all"]), (1, 1, 2))
        self.assertEqual((t["out_of_energy"], t["other_failed"], t["to_address_without_usdt"]), (1, 1, 1))
        self.assertAlmostEqual(t["trx_burned_for_energy"], 6.4285 + 0.4285 + 13.0285 + 0.0003 + 1)

    def test_bandwidth_is_counted_apart_from_energy(self):
        rows = [call(own=64285, net=345000), call(own=64285), call(fee=6428500, net=345000), call(fee=6428500),
                call(own=9, net=345000, result="REVERT")]
        t = fee_study.totals(rows)
        self.assertEqual((t["burned_none"], t["paid_bandwidth"], t["paid_bandwidth_only"]), (2, 2, 1))
        self.assertAlmostEqual(t["trx_burned_for_bandwidth"], 1.035)
        self.assertAlmostEqual(t["trx_burned_for_energy"], 12.857)

    def test_block_reader_keeps_both_fees_and_an_unknown_total(self):
        value = {"contract_address": fee_study.USDT, "owner_address": "41aa", "data": "a9059cbb"}
        block = {"block_header": {"raw_data": {"timestamp": 1}}, "transactions": [
            {"txID": i, "raw_data": {"contract": [{"type": "TriggerSmartContract", "parameter": {"value": value}}]}} for i in "ab"]}
        receipts = [{"id": "a", "fee": 1_000_000, "receipt": {"result": "SUCCESS"}}, {"id": "b", "receipt": {"net_fee": 345000, "result": "SUCCESS"}}]
        original = fee_study.request
        fee_study.request = lambda url, body=None: block if url.endswith("getblockbynum") else receipts
        try:
            first, second = fee_study.read_block(1)
        finally:
            fee_study.request = original
        self.assertEqual((first["fee"], first["net_fee"], first["energy_fee"]), (1_000_000, 0, 0))
        self.assertEqual((second["fee"], second["net_fee"]), (None, 345000))

    def test_empty_blocks_lower_the_weekly_estimate(self):
        rows = [call(fee=6428500, block=1), call(own=130285, total=130285, block=2)]
        full, _, _ = fee_study.summarize(rows, 2, 200)
        half, blocks, _ = fee_study.summarize(rows, 40, 200)
        self.assertAlmostEqual(full["window_burn_trx"], 642.85)
        self.assertAlmostEqual(half["window_burn_trx"], 32.1425)
        self.assertEqual(len(blocks), 2)

    def test_share_by_energy_uses_the_network_price_of_the_month(self):
        rows = [call(fee=64285 * 210, block=1), call(own=130285, total=130285, block=2)]
        summary, _, _ = fee_study.summarize(rows, 2, 200, 210)
        self.assertAlmostEqual(summary["share_of_energy_burned"], 64285 / (64285 + 130285))

    def test_transfers_between_the_two_typical_amounts_are_counted(self):
        rows = [call(fee=6428500)] * 3 + [call(total=130285)] * 3
        self.assertEqual(fee_study.summarize(rows, 1, 100)[0]["successful_between_the_two_medians"], 0)
        self.assertEqual(fee_study.summarize(rows + [call(total=90000)], 1, 100)[0]["successful_between_the_two_medians"], 1)

    def test_more_blocks_than_were_read_is_an_error(self):
        with self.assertRaises(ValueError):
            fee_study.summarize([call(block=1), call(block=2)], 1, 100)


class PriceWeek(unittest.TestCase):
    def test_carried_hours_are_counted_but_not_averaged(self):
        row = lambda hour, price, basis: {"hour_utc": f"2026-12-20T{hour:02d}:00:00Z", "trx_per_65000_energy": str(price), "basis": basis}
        result = price_week.figures([row(4, 1, "quote"), row(5, 2, "quote"), row(6, 9, "carried")])
        self.assertEqual((result["hours"], result["quoted"], result["carried"]), (3, 2, 1))
        self.assertEqual((result["average"], result["high"], result["largest_daily_ratio"]), (1.5, 2, 2))
        self.assertEqual(list(result["windows"]), ["04:00-06:00"])

    def test_published_week_matches_the_notes(self):
        folder = os.path.join(ROOT, "data", "fee-study")
        with open(os.path.join(folder, "2026-12", "tronergy-price-hourly.csv"), newline="") as handle:
            result = price_week.figures(list(csv.DictReader(handle)))
        with open(os.path.join(folder, "README.md"), encoding="utf-8") as handle:
            notes = handle.read()
        for figure in (f"{result['low']:.2f}", f"{result['median']:.2f}", f"{result['average']:.2f}", f"{result['high']:.2f}", f"{result['quoted']} hours",
                       f"{result['windows']['04:00-06:00']['average']:.2f}", f"{result['windows']['16:00-20:00']['average']:.2f}"):
            self.assertIn(figure, notes)


class PublishedFiles(unittest.TestCase):
    folders = sorted(glob.glob(os.path.join(ROOT, "data", "fee-study", "2*")))

    def test_hours_and_blocks_add_up_to_the_summary(self):
        self.assertTrue(self.folders)
        for folder in self.folders:
            with open(os.path.join(folder, "summary.json")) as handle:
                expected = json.load(handle)["totals"]
            for name in ("by-hour.csv", "by-block.csv"):
                with open(os.path.join(folder, name)) as handle:
                    rows = list(csv.DictReader(handle))
                for field in fee_study.FIELDS:
                    self.assertAlmostEqual(sum(float(r[field]) for r in rows), expected[field], places=3, msg=f"{name} {field}")

    def test_no_wallet_address_or_transaction_is_published(self):
        for path in glob.glob(os.path.join(ROOT, "data", "fee-study", "**", "*.*"), recursive=True):
            with open(path) as handle:
                text = handle.read()
            self.assertIsNone(re.search(r"\bT[1-9A-HJ-NP-Za-km-z]{33}\b|\b(41)?[0-9a-f]{40}\b|\b[0-9a-f]{64}\b", text), path)


if __name__ == "__main__":
    unittest.main()
