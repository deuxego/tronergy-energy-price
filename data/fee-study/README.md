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
| `tronergy-price-hourly.csv` | Tronergy's price for 65,000 energy in each of 168 hours |
| `price-check-2026-12-24.csv` | Tronergy's price next to one other seller's, read at the same moments |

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

Method and limits: https://vladyslav-prytula.github.io/tronergy-energy-price/who-pays-usdt-fees.html

Licence: CC BY 4.0, credit Tronergy with a link to https://tronergy.io.

## Our price by hour

`2026-12/tronergy-price-hourly.csv` holds our public price for 65,000 energy, rented for 1 hour, from 17 December 2026 11:00 UTC to 24 December 2026 11:00 UTC. Calculate the figures below again:

```sh
python3 tools/price_week.py data/fee-study/2026-12/tronergy-price-hourly.csv
```

- Lowest hour 1.03 TRX, median 1.49 TRX, average 1.56 TRX, highest hour 2.10 TRX.
- 04:00 to 06:00 UTC was the cheapest part of the day, with an average of 1.07 TRX. 16:00 to 20:00 UTC was the most expensive, with 1.94 TRX.
- On 22 December the highest hour cost 2.0 times the lowest hour.

**Method.** We record our own quote about every 5 minutes. The price of an hour is the average of its quotes, usually 10 or 11. On 24 December we calculated all 153 quoted hours again from the 5-minute records, and every one matched the public history.

**Example.** On 22 December 2026 the energy for one USDT transfer to someone who already held USDT cost 1.03 TRX in the hour from 04:00 UTC and 2.10 TRX in the hour from 17:00 UTC. A wallet with no energy burned about 6.43 TRX for the same transfer at any hour.

**Limits.**

- We know a price for 153 hours of 168. No quote was recorded from 20 December 17:00 UTC to 21 December 08:00 UTC. Those 15 rows are marked `carried` and repeat an older price. Leave them out.
- An hour is an average. The price moved during 19 of the 153 hours, once by 0.26 TRX.
- One week does not show whether the daily pattern will last.
- These are quotes of one seller. They leave out bandwidth and the activation of a new address, and they are not the market price.

## When another seller cost less

We are not the lowest price at every moment. On 24 December 2026 we read our public price and the public price of one other seller together, 8 times between 14:41 and 15:02 UTC. The other seller's price was lower 8 times.

| 14:41 UTC, 1 hour rental | Tronergy | Other seller | Difference |
|---|---|---|---|
| 65,000 energy | 1.9635 TRX | 1.9500 TRX | 0.0135 TRX |
| 131,000 energy | 3.9369 TRX | 3.9210 TRX | 0.0159 TRX |

All readings are in `2026-12/price-check-2026-12-24.csv`. We compared published prices and placed no order, so this says nothing about delivery. Both prices leave out bandwidth and address activation. The other seller says that its final price is calculated before payment.

Before you compare sellers, check that each price is for the same energy amount and the same time, and that it includes every fee. Another public price that we read that day looked lower than ours, but its own documentation said that a fee per order is added and not shown.
