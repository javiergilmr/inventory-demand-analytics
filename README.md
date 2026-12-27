# inventory-demand-analytics

[![tests](https://github.com/javiergilmr/inventory-demand-analytics/actions/workflows/tests.yml/badge.svg)](https://github.com/javiergilmr/inventory-demand-analytics/actions/workflows/tests.yml)

A synthetic sales, demand, inventory and replenishment ecosystem for testing replenishment strategies.

> **Everything this project produces is SIMULATED.** Commercial patterns are calibrated from the
> dunnhumby *The Complete Journey* dataset, but no table, metric or chart here is a real
> operational result of dunnhumby or of any retailer.

## What it does

- Separates **potential (unconstrained) demand** from **realized sales**: stock limits sales, and
  the gap is recorded as lost sales.
- Simulates weekly and weekday seasonality, promotions, intermittent demand, late and short
  supplier deliveries, shrink and stock constraints.
- Runs a two-echelon network: suppliers → distribution centers → stores.
- Balances stock for every node, product and day, and refuses to write a scenario that does not.
- Compares replenishment strategies under identical demand and identical supplier luck.

## Quick start

Requires Python 3.11+ and your own copy of *The Complete Journey* CSV files, which are not
distributed with this repository.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 1. Aggregate the source data into data/calibration/profile.json (once)
python -m inventory_sim calibrate --source C:\path\to\dunnhumby_complete_journey

# 2. Simulate every scenario and write all tables to output/default
python -m inventory_sim generate

# 3. Compare strategies over 10 seeds (KPIs only)
python -m inventory_sim compare --seeds 10

# 4. Check synthetic demand against the source patterns
python -m inventory_sim fidelity

# 5. Test the conclusions against changed assumptions (a few minutes)
python -m inventory_sim sensitivity --seeds 5
```

`generate` accepts `--scenarios baseline lean`, `--format csv` and `--output <folder>`.
Tests use a small fabricated profile, so they run without the source data: `pytest`.

## Output

```
output/default/
  shared/                  products, stores, suppliers, distribution_centers, product_costs,
                           holding_costs, promotions, unconstrained_demand
  scenarios/<name>/        daily_inventory_snapshots, sales_transactions, purchase_orders,
                           transfer_orders, replenishment_receipts, supplier_lead_times,
                           inventory_movements, safety_stock, stockouts, excess_inventory,
                           lost_sales
  scenario_comparison.csv
  manifest.json            seed, config and calibration hashes, consistency check results
  SIMULATED_DATA_NOTICE.txt
```

Every table carries a `data_origin = SYNTHETIC_SIMULATION` column.
With the default settings (10 stores, 200 products, 728 days, 7 scenarios) the output is about
160 MB of Parquet. Columns are described in the [data dictionary](docs/data_dictionary.md).

## Scenarios

| Scenario | What changes |
|---|---|
| `baseline` | Periodic review with statistical safety stock, z = 1.65 |
| `days_of_cover` | Min/max days of cover, no safety stock formula |
| `high_service` | z = 2.33 |
| `lean` | z = 0.84 |
| `promo_aware` | The forecast knows the planned promotion calendar and its lift |
| `censored_forecast` | The forecast learns from raw sales, ignoring stockouts |
| `supplier_disruption` | 120 days of much more frequent and longer supplier delays |

Add your own in [config/default.toml](config/default.toml): a scenario only lists what it overrides.

## Example results (simulated)

Mean over 10 seeds, default configuration, 728-day window.

| Scenario | Fill rate | Avg. inventory value | Lost margin | Total relevant cost |
|---|---:|---:|---:|---:|
| `baseline` | 97.5% | 91,710 | 10,623 | 107,580 |
| `days_of_cover` | 95.9% | 90,814 | 18,577 | 101,273 |
| `high_service` | 98.3% | 104,938 | 6,857 | 108,121 |
| `lean` | 95.8% | 77,633 | 18,705 | 111,696 |
| `promo_aware` | 99.4% | 86,366 | 3,816 | 103,135 |
| `censored_forecast` | 97.3% | 89,563 | 11,446 | 108,119 |
| `supplier_disruption` | 96.0% | 88,018 | 19,388 | 114,428 |

Total relevant cost = holding cost + ordering cost + lost margin. `promo_aware` is an upper bound,
since it uses the exact lift that generates the demand.

## How far to trust it

- **Service conclusions are robust** to the 10 changed assumptions tested.
- **Cost rankings are not.** Which scenario is cheapest depends on the assumed costs, lead times
  and volume.
- **Fidelity is partial.** 11 of 15 scored pattern checks are within tolerance. Seasonality,
  weekday profile and the size of weekly purchases differ from the source.

Details in [docs/validation.md](docs/validation.md).

## Method and limits

See [docs/methodology.md](docs/methodology.md) for the demand model, the daily sequence, the
assumptions and what is deliberately left out.
