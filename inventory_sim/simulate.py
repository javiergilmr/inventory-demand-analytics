"""Day-by-day two-echelon inventory simulation (supplier -> DC -> store).

Order of events on each day:
  1. deliveries due today are received;
  2. store demand is served from stock; unmet demand is lost (no backorders);
  3. shrink is removed;
  4. forecasts are updated from what the retailer can observe;
  5. stores order from their DC, which ships what it has;
  6. DCs order from suppliers.
"""

from dataclasses import dataclass

import numpy as np

MAX_LEAD = 90


@dataclass
class Result:
    # Daily arrays over the whole horizon, store (T,S,P) and DC (T,D,P)
    store_opening: np.ndarray
    store_receipts: np.ndarray
    sales: np.ndarray
    store_shrink: np.ndarray
    store_closing: np.ndarray
    store_on_order: np.ndarray
    store_forecast: np.ndarray
    dc_opening: np.ndarray
    dc_receipts: np.ndarray
    dc_shipments: np.ndarray    # (T,D,P) units transferred out
    dc_shrink: np.ndarray
    dc_closing: np.ndarray
    dc_on_order: np.ndarray
    transfers: dict             # one entry per order line
    purchase_orders: dict
    parameters: dict            # weekly snapshot of safety stock and reorder levels


def _cases(units, case_pack):
    return np.ceil(np.maximum(units, 0) / case_pack).astype(np.int64)


def _allocate(request_cases, available_cases):
    """Fair share of whole cases: proportional, leftovers by largest remainder."""
    total = request_cases.sum(axis=0)
    ratio = np.where(total > available_cases, available_cases / np.maximum(total, 1), 1.0)
    exact = request_cases * ratio
    given = np.floor(exact + 1e-9).astype(np.int64)
    left = np.minimum(total, available_cases) - given.sum(axis=0)
    rank = np.argsort(np.argsort(-(exact - given), axis=0, kind="stable"), axis=0, kind="stable")
    return given + ((rank < left) & (given < request_cases))


def simulate(world, policy, supply):
    T, S, P = world.demand.shape
    D = len(world.dcs)
    J = len(world.suppliers)
    pack = world.products.case_pack.to_numpy()
    moq = world.products.min_order_cases.to_numpy() * pack
    sup = world.product_supplier
    planned = world.suppliers.planned_lead_time_days.to_numpy()
    on_time = world.suppliers.on_time_probability.to_numpy()
    short_p = world.suppliers.short_shipment_probability.to_numpy()
    mean_delay = world.suppliers.mean_delay_days.to_numpy()
    transit = world.stores.transit_days.to_numpy()
    served = [np.flatnonzero(world.store_dc == d) for d in range(D)]
    weekday = world.dates.dayofweek.to_numpy()

    z = policy["service_z"]
    alpha = policy["smoothing_alpha"]
    R_s, R_d = policy["store_review_days"], policy["dc_review_days"]
    presentation = policy["min_presentation_units"]
    cover_rule = policy["type"] == "days_of_cover"

    # Forecast state, seeded with a prior that the warmup period washes out.
    level = world.base_rate.copy()
    var = np.maximum(level * 1.5, 0.05)
    prior = world.base_rate
    # Lead-time uncertainty the planner assumes, from the supplier's normal record.
    lead_std = np.sqrt((1 - on_time) * (2 - (1 - on_time))) * mean_delay

    store_on = np.ceil(prior * (R_s + 6) + presentation).astype(np.int64)
    dc_level0 = np.stack([prior[idx].sum(axis=0) for idx in served])
    dc_on = _cases(dc_level0 * (planned[sup] + R_d + 7), pack) * pack
    store_due = np.zeros((T + MAX_LEAD, S, P), dtype=np.int64)
    dc_due = np.zeros((T + MAX_LEAD, D, P), dtype=np.int64)
    # Running total of the planned promotion multiplier, for forward-looking averages.
    planned_mult = np.ones((T, S, P))
    if policy["promo_aware"]:
        planned_mult = np.where(world.promo, world.lift, 1.0)
    cum_mult = np.concatenate([np.zeros((1, S, P)), planned_mult.cumsum(axis=0)])
    store_order = np.zeros((S, P), dtype=np.int64)
    dc_order = np.zeros((D, P), dtype=np.int64)

    def cube(n):
        return np.zeros((T, n, P), dtype=np.int64)

    out = {k: cube(S) for k in ("store_opening", "store_receipts", "sales", "store_shrink",
                                "store_closing", "store_on_order")}
    out.update({k: cube(D) for k in ("dc_opening", "dc_receipts", "dc_shipments", "dc_shrink",
                                     "dc_closing", "dc_on_order")})
    out["store_forecast"] = np.zeros((T, S, P), dtype=np.float32)
    transfers, orders, params = [], [], []

    for t in range(T):
        # 1. receive
        out["store_opening"][t] = store_on
        out["dc_opening"][t] = dc_on
        store_on = store_on + store_due[t]
        dc_on = dc_on + dc_due[t]
        store_order -= store_due[t]
        # short shipments are cancelled at receipt time, so on-order drops by what was ordered
        dc_order -= dc_due[t]
        out["store_receipts"][t] = store_due[t]
        out["dc_receipts"][t] = dc_due[t]

        # 2. sell
        sales = np.minimum(world.demand[t], store_on)
        store_on = store_on - sales
        out["sales"][t] = sales

        # 3. shrink
        shrink = np.minimum(np.floor(store_on * world.shrink_rate + world.shrink_u[t]).astype(np.int64),
                            store_on)
        store_on -= shrink
        dc_shrink = np.floor(dc_on * world.shrink_rate / 4 + world.dc_shrink_u[t]).astype(np.int64)
        dc_shrink = np.minimum(dc_shrink, dc_on)
        dc_on -= dc_shrink
        out["store_shrink"][t] = shrink
        out["dc_shrink"][t] = dc_shrink

        # 4. forecast from observable data only
        observed = sales / world.dow[:, weekday[t]]
        if policy["promo_aware"]:
            observed = observed / np.where(world.promo[t], world.lift, 1.0)
        learn = np.ones((S, P), dtype=bool)
        if policy["demand_signal"] == "sales_instock":
            learn = (store_on > 0) | (observed > level)
        error = observed - level
        level = np.where(learn, level + alpha * error, level)
        var = np.where(learn, (1 - alpha) * (var + alpha * error**2), var)

        # 5. store orders
        reviewing = (t + np.arange(S)) % R_s == 0
        window = transit + R_s
        horizon = np.zeros((S, P))
        for h in range(1, int(window.max()) + 1):
            day = min(t + h, T - 1)
            factor = world.dow[:, (weekday[t] + h) % 7]
            if policy["promo_aware"]:
                factor = factor * np.where(world.promo[day], world.lift, 1.0)
            horizon += (h <= window)[:, None] * factor
        if cover_rule:
            safety = np.zeros((S, P))
            reorder = np.maximum(level * policy["min_cover_days"], presentation)
            target = np.maximum(level * policy["max_cover_days"], presentation + 1)
        else:
            safety = z * np.sqrt(window[:, None] * var)
            reorder = np.maximum(level * horizon + safety, presentation)
            target = reorder + level * policy["store_order_cover_days"]
        position = store_on + store_order
        need = np.where(reviewing[:, None] & (position <= reorder), np.ceil(target) - position, 0)
        request = _cases(need, pack)
        shipped = np.zeros((S, P), dtype=np.int64)
        for d, idx in enumerate(served):
            shipped[idx] = _allocate(request[idx], dc_on[d] // pack) * pack
            out["dc_shipments"][t, d] = shipped[idx].sum(axis=0)
        dc_on -= out["dc_shipments"][t]
        s_idx, p_idx = np.nonzero(request)
        if len(s_idx):
            actual = transit[s_idx] + world.transit_extra[t, s_idx]
            np.add.at(store_due, (t + actual, s_idx, p_idx), shipped[s_idx, p_idx])
            store_order += shipped
            transfers.append(np.column_stack([
                np.full(len(s_idx), t), s_idx, p_idx, request[s_idx, p_idx] * pack[p_idx],
                shipped[s_idx, p_idx], t + transit[s_idx], t + actual]))

        # 6. DC purchase orders
        lead = planned[sup]
        first = min(t + 1, T - 1)
        last = np.minimum(first + lead + R_d, T)
        uplift = (cum_mult[last, :, np.arange(P)].T - cum_mult[first]) / (last - first)
        expected = level * uplift
        dc_level = np.stack([expected[idx].sum(axis=0) for idx in served])
        dc_var = np.stack([var[idx].sum(axis=0) for idx in served])
        if cover_rule:
            dc_safety = np.zeros((D, P))
            dc_reorder = dc_level * np.maximum(policy["dc_min_cover_days"], lead + R_d)
            dc_target = dc_reorder + dc_level * (
                policy["dc_max_cover_days"] - policy["dc_min_cover_days"])
        else:
            dc_safety = z * np.sqrt((lead + R_d) * dc_var + (dc_level * lead_std[sup]) ** 2)
            dc_reorder = dc_level * (lead + R_d) + dc_safety
            dc_target = dc_reorder + dc_level * policy["dc_order_cover_days"]
        reviewing = (t + sup) % R_d == 0
        if reviewing.any():
            position = dc_on + dc_order
            need = np.where(reviewing & (position <= dc_reorder), np.ceil(dc_target) - position, 0)
            quantity = np.where(need > 0, _cases(np.maximum(need, moq), pack) * pack, 0)
            d_idx, p_idx = np.nonzero(quantity)
            if len(d_idx):
                j = sup[p_idx]
                day = t - world.warmup
                disrupted = supply["disruption_start_day"] <= day < supply["disruption_end_day"]
                multiplier = supply["delay_multiplier"] if disrupted else 1.0
                extra = supply["delay_extra_days"] if disrupted else 0
                late = world.late_u[t, j] < (1 - on_time[j]) * multiplier
                actual = np.minimum(planned[j] + np.where(late, world.late_days[t, j] + extra, 0),
                                    MAX_LEAD - 1)
                q = quantity[d_idx, p_idx]
                short = world.short_u[t, d_idx, p_idx] < short_p[j]
                received = np.where(short, np.floor(q * world.short_fraction[t, d_idx, p_idx]), q
                                    ).astype(np.int64)
                np.add.at(dc_due, (t + actual, d_idx, p_idx), received)
                dc_order[d_idx, p_idx] += received
                orders.append(np.column_stack([
                    np.full(len(d_idx), t), d_idx, p_idx, q, received, t + planned[j], t + actual]))
        out["store_closing"][t] = store_on
        out["store_on_order"][t] = store_order
        out["store_forecast"][t] = level
        out["dc_closing"][t] = dc_on
        out["dc_on_order"][t] = dc_order

        if (t - world.warmup) % 7 == 0 and t >= world.warmup:
            params.append((t, safety, reorder, target, dc_safety, dc_reorder, dc_target))

    def table(chunks, names):
        data = np.concatenate(chunks) if chunks else np.zeros((0, len(names)), dtype=np.int64)
        return {name: data[:, i] for i, name in enumerate(names)}

    names = ["order_day", "node", "product", "quantity_ordered", "quantity_shipped",
             "expected_day", "receipt_day"]
    parameters = {
        "day": np.array([p[0] for p in params]),
        **{key: np.stack([p[i] for p in params]) for i, key in enumerate(
            ["store_safety", "store_reorder", "store_target",
             "dc_safety", "dc_reorder", "dc_target"], start=1)},
    }
    return Result(transfers=table(transfers, names), purchase_orders=table(orders, names),
                  parameters=parameters, **out)
