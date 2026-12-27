"""Mathematical consistency checks, run on the tables that are actually written."""

import numpy as np


def _equal(a, b):
    a, b = a.align(b, fill_value=0)
    return bool((a == b).all())


def validate(shared, tables):
    """Return {check name: bool}."""
    snap = tables["daily_inventory_snapshots"]
    keys = ["date", "node_id", "product_id"]
    plain = snap.astype({"node_id": str, "product_id": str})
    ordered = plain.sort_values(["node_id", "product_id", "date"])
    previous = ordered.groupby(["node_id", "product_id"]).closing_units.shift()

    moves = tables["inventory_movements"].astype(
        {"node_id": str, "product_id": str, "movement_type": str})
    net = moves.groupby(keys).quantity.sum()
    indexed = plain.set_index(keys)
    delta = indexed.closing_units - indexed.opening_units

    sold = (tables["sales_transactions"].astype({"store_id": str, "product_id": str})
            .groupby(["date", "store_id", "product_id"]).quantity.sum())
    stores = indexed[indexed.node_type == "STORE"]
    sold.index.names = keys

    receipts = tables["replenishment_receipts"]
    got = receipts.groupby(["receipt_date", "destination_id", "product_id"]).quantity_received.sum()
    got.index.names = keys

    demand = shared["unconstrained_demand"].astype({"store_id": str, "product_id": str})
    demand = demand.set_index(["date", "store_id", "product_id"]).unconstrained_demand_units
    demand.index.names = keys

    orders = [tables["purchase_orders"], tables["transfer_orders"]]
    units = ["opening_units", "receipt_units", "sales_units", "transfer_out_units",
             "shrink_units", "closing_units", "on_order_units", "lost_sales_units"]
    return {
        "stock_balance": bool((snap.closing_units == snap.opening_units + snap.receipt_units
                               - snap.sales_units - snap.transfer_out_units
                               - snap.shrink_units).all()),
        "opening_equals_previous_closing": bool(
            ((ordered.opening_units == previous) | previous.isna()).all()),
        "no_negative_quantities": bool((snap[units] >= 0).all().all()),
        "movements_match_snapshots": _equal(delta, net),
        "transactions_match_snapshots": _equal(stores.sales_units, sold),
        "receipts_match_snapshots": _equal(indexed.receipt_units, got),
        "sales_plus_lost_equals_demand": bool(
            np.array_equal((stores.sales_units + stores.lost_sales_units).sort_index().to_numpy(),
                           demand.sort_index().to_numpy())),
        "never_ships_more_than_ordered": all(
            bool((f.quantity_shipped.fillna(0) <= f.quantity_ordered).all()) for f in orders),
        "dc_transfers_match_shipped_orders": int(snap.transfer_out_units.sum()) == int(
            tables["transfer_orders"].loc[
                tables["transfer_orders"].order_date >= snap.date.min(), "quantity_shipped"].sum()),
    }
