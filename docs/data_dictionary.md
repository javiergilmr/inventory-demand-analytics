# Data dictionary

All data is **SIMULATED**. Every table also has `data_origin = SYNTHETIC_SIMULATION`.
Identifiers are synthetic (`SYN-`). Quantities are units; money is in simulated currency units.

## Shared tables (same for every scenario)

| Table | Grain | Columns |
|---|---|---|
| `products` | product | product_id, department, commodity, brand_type, supplier_id, case_pack, min_order_cases, perishable, list_price |
| `stores` | store | store_id, dc_id, size_class, transit_days |
| `suppliers` | supplier | supplier_id, department, planned_lead_time_days, on_time_probability, mean_delay_days, short_shipment_probability |
| `distribution_centers` | DC | dc_id, stores_served |
| `product_costs` | product × period | product_id, effective_from, effective_to, unit_cost, regular_price |
| `holding_costs` | product × node type × period | product_id, node_type, effective_from, effective_to, annual_holding_rate, daily_holding_cost_per_unit |
| `promotions` | store × product × week | store_id, product_id, start_date, end_date, discount_pct, simulated_demand_lift |
| `unconstrained_demand` | day × store × product | date, store_id, product_id, unconstrained_demand_units, promotion_flag, unit_price |

`unconstrained_demand` is the simulator's ground truth. A real retailer never observes it, so do
not use it as a forecasting input when you want to mimic reality.

## Scenario tables

| Table | Grain | Columns |
|---|---|---|
| `daily_inventory_snapshots` | day × node × product | date, node_type, node_id, product_id, opening_units, receipt_units, sales_units, transfer_out_units, shrink_units, closing_units, on_order_units, lost_sales_units, stockout_flag, inventory_value, holding_cost |
| `sales_transactions` | receipt line | transaction_line_id, sold_at, date, store_id, product_id, quantity, unit_price, discount_amount, sales_value, promotion_flag |
| `purchase_orders` | supplier order line | purchase_order_id, order_line_id, order_date, supplier_id, dc_id, product_id, quantity_ordered, quantity_shipped, expected_date, receipt_date, status, unit_cost |
| `transfer_orders` | DC-to-store order line | order_line_id, order_date, dc_id, store_id, product_id, quantity_ordered, quantity_shipped, expected_date, receipt_date, status |
| `replenishment_receipts` | received line | receipt_id, receipt_date, source_type, source_id, destination_id, product_id, order_line_id, quantity_received, days_late |
| `supplier_lead_times` | received purchase line | order_line_id, supplier_id, order_date, receipt_date, planned_lead_time_days, actual_lead_time_days, delay_days |
| `inventory_movements` | day × node × product × type | movement_id, date, movement_type, node_id, product_id, quantity (signed) |
| `safety_stock` | week × node × product | date, node_type, node_id, product_id, safety_stock_units, reorder_point_units, order_up_to_units |
| `stockouts` | episode | node_type, node_id, product_id, start_date, end_date, duration_days, lost_sales_units, ongoing_at_end |
| `excess_inventory` | week × node × product with excess | date, node_type, node_id, product_id, closing_units, excess_units, excess_value |
| `lost_sales` | day × store × product with loss | date, store_id, product_id, unconstrained_demand_units, sales_units, lost_sales_units, lost_revenue, lost_margin |

## Definitions

- **stockout_flag**: the day closed with zero units. It does not by itself mean a sale was lost.
- **movement_type**: `SUPPLIER_RECEIPT`, `TRANSFER_OUT`, `TRANSFER_IN`, `SALE`, `SHRINK`.
- **status**: `OPEN`, `RECEIVED`, `RECEIVED_SHORT`, `CANCELLED` (nothing shipped).
  For an open purchase order `quantity_shipped` is empty, since the shortfall is not yet known.
- **excess**: stock above `excess_cover_days` of forecast demand (DCs: `dc_excess_cover_days`),
  never below a floor of one case plus twice the presentation stock.
- Orders placed during the warmup but received in the window are included, so `order_date` can
  precede the first snapshot date.
