"""python3 tools/tests/test_hourly_dataset.py: offline. The files and the page must agree with each other."""
import csv, json, os, re, sys, unittest
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from update_hourly_dataset import POINT_COLUMNS, point_rows


def read(name):
    with open(os.path.join(ROOT, "data", name), newline="") as f:
        return list(csv.DictReader(f))


class Points(unittest.TestCase):
    def test_only_a_quote_counts_as_observed(self):
        point = {"time": "2026-12-25T00:00:00.000Z", "priceTrx": 1.4435, "sunPerEnergy": 22.2077}
        rows = point_rows([{**point, "basis": b} for b in ("quote", "carried", "sale", None)]
                          + [{"time": point["time"], "priceTrx": None, "sunPerEnergy": None, "basis": None}], 65000, "u")
        self.assertEqual([r[5] for r in rows], ["yes", "no", "no", "no", "no"])
        self.assertEqual(rows[0], ["2026-12-25T00:00:00Z", 65000, 1.4435, 22.2077, "quote", "yes", "u"])
        self.assertEqual(rows[4][2:5], ["", "", "none"])

    def test_the_averages_follow_from_the_points(self):
        by = defaultdict(list)
        for r in read("tron-energy-price-points.csv"):
            if r["observed"] == "yes":
                by[r["hour_utc"][11:16]].append(float(r["price_trx"]))
        hourly = read("tron-energy-price-hourly.csv")
        self.assertEqual(sorted(by), [r["hour_utc"] for r in hourly])
        for r in hourly:
            v = by[r["hour_utc"]]
            self.assertEqual(len(v), int(r["samples"]))
            self.assertEqual(round(sum(v) / len(v), 4), float(r["avg_trx_per_65k"]))
            self.assertEqual((round(min(v), 4), round(max(v), 4)), (float(r["min_trx_per_65k"]), float(r["max_trx_per_65k"])))

    def test_the_points_cover_the_window_once(self):
        points = read("tron-energy-price-points.csv")
        with open(os.path.join(ROOT, "data", "tron-energy-price-hourly.json")) as f:
            meta = json.load(f)
        hours = [p["hour_utc"] for p in points]
        self.assertEqual(list(points[0]), POINT_COLUMNS)
        self.assertEqual(len(set(hours)), 168)
        self.assertEqual(hours[0][:13], meta["window"]["from"][:13])
        self.assertEqual(sum(p["basis"] == "carried" for p in points), meta["points_excluded_carried"])
        self.assertTrue(all(p["source_url"] == meta["source"] and p["energy"] == "65000" for p in points))

    def test_the_markup_names_files_that_exist_and_are_linked(self):
        with open(os.path.join(ROOT, "data.html"), encoding="utf-8") as f:
            html = f.read()
        data = json.loads(re.search(r'ld\+json">\s*(.*?)</script>', html, re.S).group(1))
        self.assertEqual(data["license"], "https://creativecommons.org/licenses/by/4.0/")
        self.assertTrue(50 <= len(data["description"]) <= 5000)
        self.assertEqual(len(data["distribution"]), 3)
        for item in data["distribution"]:
            path = item["contentUrl"].split("/tronergy-energy-price/")[1]
            self.assertTrue(os.path.getsize(os.path.join(ROOT, path)) > 0)
            self.assertIn(f'href="{path}"', html)
        self.assertNotIn("priced by the market", html)
        carried = sum(p["basis"] == "carried" for p in read("tron-energy-price-points.csv"))
        self.assertIn(f"({carried} carried points in this window", html)

    def test_the_texts_name_the_points_file_and_say_whose_price_it_is(self):
        texts = {}
        for name in ("README.md", "llms.txt", "data.html"):
            with open(os.path.join(ROOT, name), encoding="utf-8") as f:
                texts[name] = f.read()
            self.assertIn("data/tron-energy-price-points.csv", texts[name], name)
        self.assertNotIn("market-based", texts["llms.txt"])
        self.assertIn("Tronergy's own price", texts["llms.txt"])
        self.assertNotIn("repeat an older price or have none", texts["data.html"])
        self.assertIn("<code>sale</code> is the average price sold in that hour", texts["data.html"])


if __name__ == "__main__":
    unittest.main()
