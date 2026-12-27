"""Scenario KPIs over the evaluation window. All values are simulated."""

import numpy as np


def scenario_metrics(world, result, supply):
    w = world.warmup
    demand, sales = world.demand[w:], result.sales[w:]
    lost = demand - sales
    cost = world.cost[w:]
    price = world.price[w:][:, None, :] * np.where(world.promo[w:], 1 - world.discount, 1.0)
    store_value = result.store_closing[w:] * cost[:, None, :]
    dc_value = result.dc_closing[w:] * cost[:, None, :]
    holding = ((store_value * world.store_rate).sum() + (dc_value * world.dc_rate).sum()) / 365

    def lines(raw):
        return int(((raw["order_day"] >= w) & (raw["quantity_shipped"] > 0)).sum())

    ordering = (lines(result.purchase_orders) * supply["order_cost_per_po_line"]
                + lines(result.transfers) * supply["order_cost_per_transfer_line"])
    lost_margin = (lost * (price - cost[:, None, :])).sum()
    avg_value = (store_value.sum() + dc_value.sum()) / world.days
    cogs = (sales * cost[:, None, :]).sum()
    return {
        "unconstrained_demand_units": int(demand.sum()),
        "sales_units": int(sales.sum()),
        "lost_sales_units": int(lost.sum()),
        "fill_rate": float(sales.sum() / demand.sum()),
        "store_in_stock_rate": float((result.store_closing[w:] > 0).mean()),
        "dc_in_stock_rate": float((result.dc_closing[w:] > 0).mean()),
        "sales_value": float((sales * price).sum()),
        "lost_revenue": float((lost * price).sum()),
        "lost_margin": float(lost_margin),
        "avg_inventory_value": float(avg_value),
        "inventory_turnover_annualized": float(cogs / avg_value * 365 / world.days),
        "holding_cost": float(holding),
        "ordering_cost": float(ordering),
        "total_relevant_cost": float(holding + ordering + lost_margin),
    }
