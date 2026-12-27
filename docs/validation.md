# Validation

SIMULATED DATA. Every record and metric here was produced by inventory_sim. Commercial patterns were calibrated from the dunnhumby 'The Complete Journey' dataset, but none of this is a real operational result of dunnhumby or of any retailer.

Results of the default configuration. Regenerate with `python -m inventory_sim fidelity` and
`python -m inventory_sim sensitivity --seeds 5`.

## Fidelity to the source patterns

11 of 15 scored checks are within tolerance; 2 have too little source data to score.

`input` patterns are used to generate demand, so matching them shows the generator applies them correctly. `emergent` patterns are not imposed directly and are the stronger test. Both are compared with the same data used for calibration (no hold-out period).

| Check | Kind | Source | Synthetic | Error | Tolerance | Result |
|---|---|---:|---:|---:|---:|---|
| weekly seasonality (mean abs. error of index) | input |  |  | 0.171 | 0.100 | **outside** |
| weekday profile (mean abs. error of index) | input |  |  | 0.087 | 0.050 | **outside** |
| promotion lift, DELI | input | 1.565 | 1.536 | 0.019 | 0.200 | within |
| promotion lift, DRUG GM | input | 2.162 | 2.176 | 0.006 | 0.200 | within |
| promotion lift, GROCERY | input | 3.247 | 3.244 | 0.001 | 0.200 | within |
| promotion lift, MEAT | input | 4.275 | 3.568 | 0.165 | 0.200 | within |
| promotion lift, MEAT-PCKGD | input | 2.522 | 2.535 | 0.005 | 0.200 | within |
| promotion lift, NUTRITION | input | 1.795 | 1.690 |  |  | not scored |
| promotion lift, PASTRY | input | 4.325 | 3.464 | 0.199 | 0.200 | within |
| promotion lift, PRODUCE | input | 3.856 | 3.505 | 0.091 | 0.200 | within |
| promotion lift, SEAFOOD-PCKGD | input | 0.000 | 1.500 |  |  | not scored |
| share of product-store-weeks on promotion | input | 0.132 | 0.119 | 0.013 | 0.030 | within |
| share of weeks without sales | emergent | 0.954 | 0.925 | 0.028 | 0.050 | within |
| units per selling week | emergent | 1.995 | 1.540 | 0.228 | 0.200 | **outside** |
| variability of selling weeks (median CV^2) | emergent | 0.133 | 0.045 | 0.660 | 0.200 | **outside** |
| volume share of top 20% products | emergent | 0.707 | 0.710 | 0.002 | 0.050 | within |
| store volume shares (largest abs. difference) | input |  |  | 0.003 | 0.020 | within |

### Reading the checks that fall outside

- **Weekly seasonality and weekday profile.** The generator reproduces the indices it is given
  closely in all but the smallest department. The gap is in the input: indices are computed per
  department over all products and stores, while the sampled assortment behaves differently,
  most clearly in produce and in departments with very few units.
- **Units per selling week and their variability.** Synthetic purchases are less bunched than the
  source. Part of this may come from the method: thinning demand unit by unit to panel volume
  breaks up multi-unit purchases. The test cannot separate that from a real gap in the model.

## Sensitivity of the conclusions

Each variant changes one assumption. A conclusion holds in a variant when the mean paired difference over the seeds keeps its sign; the cell also shows in how many seeds it does.

| Conclusion | base | holding_half | holding_double | ordering_half | ordering_double | lost_sale_x3 | demand_half | demand_double | lead_time_short | lead_time_long | weak_promotions |
|---|---|---|---|---|---|---|---|---|---|---|---|
| higher z serves more demand | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 |
| lower z serves less demand | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 |
| knowing promotions serves more demand | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 |
| knowing promotions costs less | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | **NO** 1/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 3/5 |
| supplier disruption serves less demand | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 |
| ignoring censoring serves less demand | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 4/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 |
| days of cover is cheaper than baseline | yes 5/5 | yes 5/5 | yes 5/5 | **NO** 1/5 | yes 5/5 | **NO** 0/5 | yes 5/5 | **NO** 2/5 | yes 5/5 | yes 5/5 | yes 5/5 |
| days of cover serves less than baseline | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 | yes 5/5 |

### Cheapest scenario per variant

| Variant | Scenario |
|---|---|
| base | `days_of_cover` |
| holding_half | `days_of_cover` |
| holding_double | `promo_aware` |
| ordering_half | `promo_aware` |
| ordering_double | `days_of_cover` |
| lost_sale_x3 | `promo_aware` |
| demand_half | `days_of_cover` |
| demand_double | `promo_aware` |
| lead_time_short | `days_of_cover` |
| lead_time_long | `promo_aware` |
| weak_promotions | `days_of_cover` |

### Reading

The claims about service level hold in every variant. The cost claims depend on the assumptions:
`days_of_cover` stops being cheaper than `baseline` when ordering is cheap, lost sales weigh more
or demand doubles, and `promo_aware` costs more than `baseline` when ordering cost doubles.
