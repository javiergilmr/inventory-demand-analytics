# Methodology

All outputs are simulations. None is a real operational result of dunnhumby or of any retailer.

## 1. Calibration

`calibrate` reads `transaction_data.csv`, `product.csv` and `causal_data.csv` and keeps only
aggregates. No household, basket, store or product identifier from the source is stored.

| Element | How it is derived |
|---|---|
| Stores | The `n_stores` with most transaction lines |
| Products | Sampled from fast (40%), medium (35%) and slow (25%) velocity terciles, nine merchandise departments |
| Demand rate | Weekly units per store-product, averaged 50/50 with product rate × store share |
| Weekly seasonality | Department units per active store, folded to 52 weeks and smoothed |
| Weekday profile | Department units by `DAY mod 7`, with one rotation shared by all departments |
| Promotion lift | Promoted vs. regular weeks **within the same product and store**, clipped to 1.15–3.5 |
| Promotion frequency and depth | Share of product-store-weeks in `causal_data`; median retail discount |
| Price | Median shelf price before loyalty and coupon-match discounts |

Weeks 1–16 (panel ramp-up) and 102 (partial) are excluded. So are fuel and miscellaneous
departments and lines with more than 50 units.

## 2. Potential demand

For each day, store and product:

`mean = base rate × demand_scale × week index × weekday index × promotion lift`

Gamma noise is applied, then:

- **Regular series:** Poisson (negative binomial overall).
- **Slow series** (below `intermittent_threshold` units/day): occasional purchase occasions of one
  or more units.

At the default scale most store-product series are intermittent, as is usual at this grain.

## 3. Daily sequence

1. Deliveries due today are received.
2. Demand is served from stock. Unmet demand is lost; there are no backorders.
3. Shrink is removed.
4. Forecasts are updated (exponential smoothing on deseasonalized weekday sales).
5. Stores review and order in whole cases. The DC ships what it has, sharing scarce cases fairly;
   the unshipped part is cancelled.
6. DCs review and order from suppliers. Deliveries may be late or short.

Stock balance, for every node, product and day:

`closing = opening + receipts − sales − transfers out − shrink`

and `opening(t) = closing(t−1)`.

## 4. Policies

- `safety_stock`: reorder point = expected demand over transit + review period +
  `z × sqrt(period × forecast error variance)`. DCs add supplier lead-time variability.
- `days_of_cover`: fixed minimum and maximum days of forecast demand.
- `demand_signal = sales_instock`: a day that ends out of stock only raises the forecast, because
  its sales are a lower bound of demand. `sales_raw` learns from every day.

## 5. Fair comparison

Demand, promotions, supplier delays, short shipments, late trucks and shrink draws are generated
from the seed, independently of the policy. Differences between scenarios of one seed therefore
come from the strategy or from the scenario's supply conditions. Use `compare` to see how much
results move across seeds.

## 6. Consistency checks

Run on every written scenario; a failure stops the run.

stock balance · opening equals previous closing · no negative quantities · movements reconcile
with snapshots · transactions reconcile with sales · receipts reconcile with snapshots ·
sales + lost sales = potential demand · shipped ≤ ordered · DC outflows match transfer orders

## 7. Assumptions and limits

- **Volume.** The source is a household panel, so `demand_scale` (60) is an assumption, not an estimate.
- **Calendar.** Source days are anonymous. Dates are synthetic, and the busiest source weekday
  overall is taken to be Saturday.
- **Department-level seasonality.** Products of a department share one weekly and weekday profile,
  so item-specific seasons (much of fresh produce) are lost. See [validation](validation.md).
- **Invented supply side.** Suppliers, DCs, lead times, delays, case packs, margins, unit costs,
  holding and ordering costs are not in the source at all.
- **Promotions.** Lift estimated from observational data includes selection effects. Discounts are
  capped so that no promotion sells below cost.
- **Planner knowledge.** The planner knows the weekday profile and starts from the true base rate,
  which the warmup largely washes out. `promo_aware` also knows the exact lift, so it is optimistic.
- **Not modelled.** Substitution and cannibalization between products, price elasticity outside
  promotions, shelf-life expiry, supplier capacity, lateral transshipments, returns, new or
  discontinued products.
