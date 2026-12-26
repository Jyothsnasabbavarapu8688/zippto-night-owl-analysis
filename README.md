# Zippto Night Owl Analysis (`00:00–04:00 IST`)

Reproducible DuckDB/Python pipeline, Streamlit dashboard, and CFO decision memo evaluating whether midnight-to-4 AM delivery is margin-positive after fixed night store costs (`₹2,300` per night-enabled store-night, including zero-order nights) and reading out the free-delivery experiment.

- **Live Dashboard:** https://zippto-night-owl-analysis-3hshoso6njbemtlcxyxvna.streamlit.app/
- **Decision:** **Do not roll out free delivery universally.** Night delivery is **-₹21.52/order** (**-₹631,513.43** since launch across 29,343 night orders, including ₹2,060,800.00 in fixed night store costs) vs. **+₹97.17/order** for Day. The raw `+14.85%` experiment lift (`0.7467` vs `0.6501` orders/user) decays to **+7.47% (NS)** in Week 15 and **-0.03% (null)** in Week 16.

## Reproducibility Order
1. `notebooks/00_load_and_inspect.py` — loads raw CSVs and `cost_sheet.json` into `zippto.duckdb`
2. `notebooks/01_clean_and_audit.py` — profiles raw anomalies (`legacy_pos` UTC timestamps, city variants, refunds, test rows)
3. `notebooks/02_clean_m2_m3.py` — M1 cleaning, M2 unit economics with zero-order store-night spine, M3 answers, and `exports/dashboard_orders_cube.csv`
4. `notebooks/03_experiment_m4.py` — SRM, ITT CIs/p-values, weekly novelty curve (`exports/m4_weekly_novelty.csv`), and daytime halo (`exports/bonus_day_halo.csv`)

## Key Cleaning Notes
- **Duplicates:** 3,702 duplicate `order_id` rows removed (340,249 → 336,547).
- **Test overlap:** 917 raw `is_test = True` rows; 17 overlapped with duplicates, leaving 900 removed after deduplication.
- **Timezone:** 102,224 `legacy_pos` UTC (`...Z`) rows converted to IST (`+05:30`).
- **Refunds:** 10,128 `REFUNDED` rows kept separate from delivered counts for Net GMV and refund-rate math.

## 12 Questions Summary (Since Launch, Unless Noted)
| # | Question | Result |
|---|---|---|
| 1 | Delivered orders (16w) | 316,981 |
| 2 | Net GMV by city | Bengaluru ₹32.12M, Mumbai ₹29.16M, Gurugram ₹17.01M, Hyderabad ₹16.81M |
| 3 | Night order share | 16.89% |
| 4 | AOV (Night vs. Day) | ₹475.08 vs. ₹575.30 |
| 5 | On-time % (Night vs. Day) | 80.31% vs. 66.58% |
| 6 | Contribution margin/order | Night -₹21.52, Day +₹97.17 |
| 7 | Most negative night city | Hyderabad (-₹52.14/order), then Gurugram (-₹50.65) |
| 8 | Night repeat rate | 85.72% |
| 9 | Refund rate (GMV %) | Night 3.71%, Day 1.66% |
| 10 | Duplicate order rows removed | 3,702 |
| 11 | Raw UTC rows (`legacy_pos`) | 102,224 |
| 12 | Free-delivery lift (orders/user) | 0.7467 vs. 0.6501 (+14.85% raw; fades to null by W16) |
