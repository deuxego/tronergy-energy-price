# Who pays the TRON fee for USDT transfers

One folder per month. Each folder holds totals only. There are no wallet addresses in it.

| File | Content |
|---|---|
| `summary.json` | Sample size, period, totals and estimates |
| `by-result.csv` | Transfers by how the energy was paid |
| `by-hour.csv` | The same totals for each UTC hour |
| `by-block.csv` | The same totals for each block that was read and held USDT calls |
| `tronergy-price.json` | Tronergy's own price range for 65,000 energy in the same period |
| `network.json` | TRON energy and bandwidth prices |

Read some blocks again and compare them with the list:

```sh
python3 tools/fee_study.py check data/fee-study/2026-12/by-block.csv --blocks 20
```

Add a month:

```sh
python3 tools/fee_study.py sample
python3 tools/fee_study.py summarize local/rows.json data/fee-study/2027-01
python3 tools/build_fee_pages.py
```

Then read `who-pays-usdt-fees.html` once and check that every sentence still fits the new numbers.

`local/rows.json` holds wallet addresses. Git ignores that folder. Do not publish the file.

Method and limits: https://deuxego.github.io/tronergy-energy-price/who-pays-usdt-fees.html

Licence: CC BY 4.0, credit Tronergy with a link to https://tronergy.io.
