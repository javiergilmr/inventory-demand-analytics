"""Build the relational tables (evaluation window only) from a world and a simulation."""

import numpy as np
import pandas as pd


def _categorical(values, codes):
    return pd.Categorical.from_codes(codes, categories=list(values))


def _grid(world, n_nodes):
    """Index arrays for a flattened (days, nodes, products) cube."""
    P = len(world.products)
    d, n, p = np.indices((world.days, n_nodes, P))
    return d.ravel(), n.ravel(), p.ravel()


def _dates(world, index):
    return world.dates.to_numpy()[index]


def shared_tables(world):
    """Master data, promotions and potential demand: identical for every scenario."""
    w = world.warmup
    store_ids, product_ids = world.stores.store_id, world.products.product_id
    d, s, p = _grid(world, len(world.stores))
    promo = world.promo[w:].ravel()
    regular = world.price[w:][d, p]
    demand = pd.DataFrame({
        "date": _dates(world, w + d),
        "store_id": _categorical(store_ids, s),
        "product_id": _categorical(product_ids, p),
        "unconstrained_demand_units": world.demand[w:].ravel(),
        "promotion_flag": promo,
        "unit_price": np.round(regular * np.where(promo, 1 - world.discount[p], 1.0), 2),
    })

    # One row per store-product-week on promotion.
    week = d // 7
    flags = pd.DataFrame({"week": week, "s": s, "p": p})[promo].drop_duplicates()
    start = world.dates[w] + pd.to_timedelta(flags.week.to_numpy() * 7, unit="D")
    end = start + pd.Timedelta(days=6)
    promotions = pd.DataFrame({
        "store_id": _categorical(store_ids, flags.s.to_numpy()),
        "product_id": _categorical(product_ids, flags.p.to_numpy()),
        "start_date": start,
        "end_date": end.where(end <= world.dates[-1], world.dates[-1]),
        "discount_pct": world.discount[flags.p.to_numpy()],
        "simulated_demand_lift": world.lift[flags.p.to_numpy()],
    })

    # Cost versions: one row per product and unchanged-cost period.
    cost = world.cost[w:]
    price = world.price[w:]
    changes = np.vstack([np.ones((1, cost.shape[1]), bool), cost[1:] != cost[:-1]])
    rows = []
    for i, product in enumerate(product_ids):
        starts = np.flatnonzero(changes[:, i])
        ends = np.append(starts[1:], world.days) - 1
        for a, b in zip(starts, ends):
            rows.append((product, world.dates[w + a], world.dates[w + b], cost[a, i], price[a, i], i))
    costs = pd.DataFrame(rows, columns=[
        "product_id", "effective_from", "effective_to", "unit_cost", "regular_price", "i"])

    holding = []
    for node_type, rates in (("STORE", world.store_rate), ("DC", world.dc_rate)):
        part = costs[["product_id", "effective_from", "effective_to", "unit_cost"]].copy()
        part.insert(1, "node_type", node_type)
        part["annual_holding_rate"] = rates[costs.i.to_numpy()]
        part["daily_holding_cost_per_unit"] = part.unit_cost * part.annual_holding_rate / 365
        holding.append(part.drop(columns="unit_cost"))

    return {
        "products": world.products.copy(),
        "stores": world.stores.copy(),
        "suppliers": world.suppliers.copy(),
        "distribution_centers": world.dcs.copy(),
        "product_costs": costs.drop(columns="i"),
        "holding_costs": pd.concat(holding, ignore_index=True),
        "promotions": promotions,
        "unconstrained_demand": demand,
    }


def _snapshots(world, result):
    w = world.warmup
    frames = []
    for node_type, node_ids, prefix, rates in (
        ("STORE", world.stores.store_id, "store", world.store_rate),
        ("DC", world.dcs.dc_id, "dc", world.dc_rate),
    ):
        d, n, p = _grid(world, len(node_ids))

        def cube(name):
            return getattr(result, f"{prefix}_{name}")[w:].ravel()

        sales = result.sales[w:].ravel() if prefix == "store" else np.zeros(len(d), dtype=np.int64)
        demand = world.demand[w:].ravel() if prefix == "store" else np.zeros(len(d), dtype=np.int64)
        transfers = (result.dc_shipments[w:].ravel() if prefix == "dc"
                     else np.zeros(len(d), dtype=np.int64))
        closing = cube("closing")
        cost = world.cost[w:][d, p]
        frames.append(pd.DataFrame({
            "date": _dates(world, w + d),
            "node_type": node_type,
            "node_id": np.asarray(node_ids)[n],
            "product_id": _categorical(world.products.product_id, p),
            "opening_units": cube("opening"),
            "receipt_units": cube("receipts"),
            "sales_units": sales,
            "transfer_out_units": transfers,
            "shrink_units": cube("shrink"),
            "closing_units": closing,
            "on_order_units": cube("on_order"),
            "lost_sales_units": demand - sales,
            "stockout_flag": closing == 0,
            "inventory_value": np.round(closing * cost, 4),
            "holding_cost": np.round(closing * cost * rates[p] / 365, 6),
        }))
    frame = pd.concat(frames, ignore_index=True)
    frame["node_type"] = frame.node_type.astype("category")
    frame["node_id"] = frame.node_id.astype("category")
    return frame


def _order_lines(world, raw, prefix, node_ids, node_column, shipped_known_at_order):
    """Order lines that were placed or received inside the evaluation window."""
    w, T = world.warmup, len(world.dates)
    keep = (raw["order_day"] >= w) | ((raw["receipt_day"] >= w) & (raw["receipt_day"] < T))
    data = {k: v[keep] for k, v in raw.items()}
    n = len(data["order_day"])
    calendar = pd.date_range(world.dates[0], periods=T + 120, freq="D").to_numpy()
    received = data["receipt_day"] < T
    frame = pd.DataFrame({
        "order_line_id": [f"{prefix}{i:08d}" for i in range(1, n + 1)],
        "order_date": calendar[data["order_day"]],
        node_column: np.asarray(node_ids)[data["node"]],
        "product_id": np.asarray(world.products.product_id)[data["product"]],
        "quantity_ordered": data["quantity_ordered"],
        "quantity_shipped": data["quantity_shipped"],
        "expected_date": calendar[data["expected_day"]],
    })
    frame["receipt_date"] = pd.Series(calendar[data["receipt_day"]]).where(received)
    frame.loc[data["quantity_shipped"] == 0, "receipt_date"] = pd.NaT
    # A supplier's short shipment is only known on arrival; a DC's is known when it ships.
    known = received | shipped_known_at_order
    cancelled = known & (data["quantity_shipped"] == 0)
    frame["quantity_shipped"] = frame.quantity_shipped.astype("Int64").where(known)
    frame["status"] = np.select(
        [cancelled, ~received, data["quantity_shipped"] < data["quantity_ordered"]],
        ["CANCELLED", "OPEN", "RECEIVED_SHORT"], "RECEIVED")
    return frame, data


def scenario_tables(world, result, config, scenario):
    w = world.warmup
    store_ids = world.stores.store_id.to_numpy()
    product_ids = world.products.product_id
    dc_ids = world.dcs.dc_id.to_numpy()

    po, po_raw = _order_lines(world, result.purchase_orders, "PO", dc_ids, "dc_id", False)
    supplier = world.product_supplier[po_raw["product"]]
    po.insert(2, "supplier_id", world.suppliers.supplier_id.to_numpy()[supplier])
    keys = po[["order_date", "supplier_id", "dc_id"]]
    po.insert(0, "purchase_order_id", [f"POH{i + 1:07d}" for i in
              keys.groupby(list(keys.columns), sort=True).ngroup()])
    calendar = pd.date_range(world.dates[0], periods=len(world.dates) + 120, freq="D")
    po["unit_cost"] = world.cost[
        np.minimum(po_raw["order_day"], len(world.dates) - 1), po_raw["product"]]

    to, to_raw = _order_lines(world, result.transfers, "TO", store_ids, "store_id", True)
    to.insert(2, "dc_id", dc_ids[world.store_dc[to_raw["node"]]])

    lead = po[po.receipt_date.notna()]
    lead_times = pd.DataFrame({
        "order_line_id": lead.order_line_id,
        "supplier_id": lead.supplier_id,
        "order_date": lead.order_date,
        "receipt_date": lead.receipt_date,
        "planned_lead_time_days": (lead.expected_date - lead.order_date).dt.days,
        "actual_lead_time_days": (lead.receipt_date - lead.order_date).dt.days,
    })
    lead_times["delay_days"] = lead_times.actual_lead_time_days - lead_times.planned_lead_time_days

    receipts = []
    for frame, source_type, source, destination in (
        (po, "SUPPLIER", "supplier_id", "dc_id"), (to, "DC", "dc_id", "store_id")):
        got = frame[frame.receipt_date.between(world.dates[w], world.dates[-1])]
        receipts.append(pd.DataFrame({
            "receipt_date": got.receipt_date,
            "source_type": source_type,
            "source_id": got[source],
            "destination_id": got[destination],
            "product_id": got.product_id,
            "order_line_id": got.order_line_id,
            "quantity_received": got.quantity_shipped.astype(np.int64),
            "days_late": (got.receipt_date - got.expected_date).dt.days,
        }))
    receipts = pd.concat(receipts, ignore_index=True)
    receipts.insert(0, "receipt_id", [f"RC{i:08d}" for i in range(1, len(receipts) + 1)])

    movements = []

    def movement(kind, node_ids, cube, sign):
        d, n, p = np.nonzero(cube[w:])
        movements.append(pd.DataFrame({
            "date": _dates(world, w + d),
            "movement_type": kind,
            "node_id": node_ids[n],
            "product_id": np.asarray(product_ids)[p],
            "quantity": sign * cube[w:][d, n, p],
        }))

    movement("SUPPLIER_RECEIPT", dc_ids, result.dc_receipts, 1)
    movement("TRANSFER_OUT", dc_ids, result.dc_shipments, -1)
    movement("TRANSFER_IN", store_ids, result.store_receipts, 1)
    movement("SALE", store_ids, result.sales, -1)
    movement("SHRINK", store_ids, result.store_shrink, -1)
    movement("SHRINK", dc_ids, result.dc_shrink, -1)
    movements = pd.concat(movements, ignore_index=True).sort_values("date", kind="stable")
    movements.insert(0, "movement_id", np.arange(1, len(movements) + 1))
    for column in ("movement_type", "node_id", "product_id"):
        movements[column] = movements[column].astype("category")

    # Sales transactions: split each day's units into receipt lines.
    d, s, p = np.nonzero(result.sales[w:])
    units = result.sales[w:][d, s, p]
    rng = np.random.default_rng([config["world"]["seed"], 7])
    cell = np.repeat(np.arange(len(units)), units)
    new_line = rng.random(len(cell)) < 1 / np.maximum(world.units_per_line[p], 1.0)[cell]
    new_line[np.concatenate([[True], cell[1:] != cell[:-1]])[: len(cell)]] = True
    line = np.cumsum(new_line) - 1
    quantity = np.bincount(line)
    cell = cell[new_line]
    d, s, p = d[cell], s[cell], p[cell]
    promo = world.promo[w:][d, s, p]
    regular = world.price[w:][d, p]
    unit_price = np.round(regular * np.where(promo, 1 - world.discount[p], 1.0), 2)
    second = rng.integers(8 * 3600, 22 * 3600, size=len(d))
    sales = pd.DataFrame({
        "transaction_line_id": np.arange(1, len(d) + 1),
        "sold_at": _dates(world, w + d) + second.astype("timedelta64[s]"),
        "date": _dates(world, w + d),
        "store_id": _categorical(store_ids, s),
        "product_id": _categorical(product_ids, p),
        "quantity": quantity,
        "unit_price": unit_price,
        "discount_amount": np.round((regular - unit_price) * quantity, 2),
        "sales_value": np.round(unit_price * quantity, 2),
        "promotion_flag": promo,
    })

    lost_cube = world.demand[w:] - result.sales[w:]
    d, s, p = np.nonzero(lost_cube)
    lost = lost_cube[d, s, p]
    promo = world.promo[w:][d, s, p]
    price = world.price[w:][d, p] * np.where(promo, 1 - world.discount[p], 1.0)
    lost_sales = pd.DataFrame({
        "date": _dates(world, w + d),
        "store_id": _categorical(store_ids, s),
        "product_id": _categorical(product_ids, p),
        "unconstrained_demand_units": world.demand[w:][d, s, p],
        "sales_units": result.sales[w:][d, s, p],
        "lost_sales_units": lost,
        "lost_revenue": np.round(lost * price, 2),
        "lost_margin": np.round(lost * (price - world.cost[w:][d, p]), 2),
    })

    policy = config["policy"] | config["scenarios"][scenario].get("policy", {})
    parts_stock, parts_out, parts_excess = [], [], []
    params = result.parameters
    for node_type, node_ids, prefix, cover in (
        ("STORE", store_ids, "store", policy["excess_cover_days"]),
        ("DC", dc_ids, "dc", policy["dc_excess_cover_days"]),
    ):
        k, n, p = np.indices((len(params["day"]), len(node_ids), len(product_ids)))
        k, n, p = k.ravel(), n.ravel(), p.ravel()
        parts_stock.append(pd.DataFrame({
            "date": _dates(world, params["day"][k]),
            "node_type": node_type,
            "node_id": node_ids[n],
            "product_id": np.asarray(product_ids)[p],
            "safety_stock_units": np.round(params[f"{prefix}_safety"].ravel(), 2),
            "reorder_point_units": np.round(params[f"{prefix}_reorder"].ravel(), 2),
            "order_up_to_units": np.round(params[f"{prefix}_target"].ravel(), 2),
        }))

        # Stockout episodes: runs of consecutive days closing with no stock.
        empty = getattr(result, f"{prefix}_closing")[w:] == 0
        flat = empty.transpose(1, 2, 0).reshape(-1, world.days).astype(np.int8)
        edges = np.diff(np.pad(flat, ((0, 0), (1, 1))), axis=1)
        series, start = np.nonzero(edges == 1)
        _, end = np.nonzero(edges == -1)
        n, p = np.divmod(series, len(product_ids))
        lost_units = np.zeros(len(series), dtype=np.int64)
        if prefix == "store":
            running = np.pad(lost_cube.transpose(1, 2, 0).reshape(-1, world.days).cumsum(axis=1),
                             ((0, 0), (1, 0)))
            lost_units = running[series, end] - running[series, start]
        parts_out.append(pd.DataFrame({
            "node_type": node_type,
            "node_id": node_ids[n],
            "product_id": np.asarray(product_ids)[p],
            "start_date": _dates(world, w + start),
            "end_date": _dates(world, w + end - 1),
            "duration_days": end - start,
            "lost_sales_units": lost_units,
            "ongoing_at_end": end == world.days,
        }))

        # Excess: weekly, stock above the allowed days of forecast cover.
        weekly = np.arange(6, world.days, 7)
        closing = getattr(result, f"{prefix}_closing")[w:][weekly]
        level = result.store_forecast[w:][weekly].astype(float)
        if prefix == "dc":
            level = np.stack([level[:, world.store_dc == i].sum(axis=1)
                              for i in range(len(dc_ids))], axis=1)
        floor = 2 * policy["min_presentation_units"] + world.products.case_pack.to_numpy()
        excess = np.maximum(closing - np.ceil(np.maximum(level * cover, floor)), 0).astype(np.int64)
        k, n, p = np.nonzero(excess)
        cost = world.cost[w:][weekly[k], p]
        parts_excess.append(pd.DataFrame({
            "date": _dates(world, w + weekly[k]),
            "node_type": node_type,
            "node_id": node_ids[n],
            "product_id": np.asarray(product_ids)[p],
            "closing_units": closing[k, n, p],
            "excess_units": excess[k, n, p],
            "excess_value": np.round(excess[k, n, p] * cost, 2),
        }))

    return {
        "daily_inventory_snapshots": _snapshots(world, result),
        "sales_transactions": sales,
        "purchase_orders": po,
        "transfer_orders": to,
        "replenishment_receipts": receipts,
        "supplier_lead_times": lead_times,
        "inventory_movements": movements,
        "safety_stock": pd.concat(parts_stock, ignore_index=True),
        "stockouts": pd.concat(parts_out, ignore_index=True),
        "excess_inventory": pd.concat(parts_excess, ignore_index=True),
        "lost_sales": lost_sales,
    }
