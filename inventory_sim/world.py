"""Master data, potential (unconstrained) demand and every exogenous random draw.

Nothing here depends on the replenishment policy, so all scenarios built from the
same seed face the same demand, promotions, supplier delays and shrink luck.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

PERISHABLE = {"PRODUCE", "MEAT", "MEAT-PCKGD", "DELI", "PASTRY", "SEAFOOD-PCKGD"}


@dataclass
class World:
    dates: pd.DatetimeIndex      # warmup + evaluation days
    warmup: int
    stores: pd.DataFrame
    dcs: pd.DataFrame
    suppliers: pd.DataFrame
    products: pd.DataFrame
    store_dc: np.ndarray         # (S,)
    product_supplier: np.ndarray # (P,)
    demand: np.ndarray           # (T, S, P) potential demand in units
    promo: np.ndarray            # (T, S, P) bool
    lift: np.ndarray             # (P,)
    units_per_line: np.ndarray   # (P,)
    discount: np.ndarray         # (P,)
    dow: np.ndarray              # (P, 7)
    base_rate: np.ndarray        # (S, P) mean units/day before season and promotions
    price: np.ndarray            # (T, P) regular shelf price
    cost: np.ndarray             # (T, P) unit cost
    store_rate: np.ndarray       # (P,) annual holding rate in stores
    dc_rate: np.ndarray          # (P,) annual holding rate in DCs
    shrink_rate: float
    shrink_u: np.ndarray         # (T, S, P)
    dc_shrink_u: np.ndarray      # (T, D, P)
    transit_extra: np.ndarray    # (T, S) late store deliveries
    late_u: np.ndarray           # (T, J)
    late_days: np.ndarray        # (T, J)
    short_u: np.ndarray          # (T, D, P)
    short_fraction: np.ndarray   # (T, D, P)

    @property
    def days(self):
        return len(self.dates) - self.warmup


def _ids(prefix, n, width):
    return [f"SYN-{prefix}{i:0{width}d}" for i in range(1, n + 1)]


def build_world(config, profile):
    cfg = config["world"]
    seed_seq = np.random.SeedSequence(cfg["seed"])
    master, dem, promo_rng, supply = (np.random.default_rng(s) for s in seed_seq.spawn(4))

    pair = np.array(profile["pair_weekly_units"], dtype=float)
    S, P = pair.shape
    D, J = cfg["n_dcs"], cfg["n_suppliers"]
    warmup = cfg["warmup_days"]
    T = warmup + cfg["days"]
    start = pd.Timestamp(cfg["start_date"])
    dates = pd.date_range(start - pd.Timedelta(days=warmup), periods=T, freq="D")

    deps = profile["departments"]
    prod = pd.DataFrame(profile["products"])
    lift = np.array([deps[d]["promo_lift"] for d in prod.department])
    lift = 1 + (lift - 1) * cfg["promo_lift_multiplier"]
    discount = np.array([deps[d]["promo_discount"] for d in prod.department])
    freq = np.array([deps[d]["promo_frequency"] for d in prod.department])
    dow = np.array([deps[d]["dow_index"] for d in prod.department])
    season = np.array([deps[d]["week_index"] for d in prod.department]).T  # (52, P)
    base_rate = pair * cfg["demand_scale"] / 7.0

    # Promotions: weekly, decided per product; most stores take part.
    week_of_day = (np.arange(T) - warmup) // 7
    week_of_day -= week_of_day.min()
    W = week_of_day.max() + 1
    chain = promo_rng.random((W, P)) < freq
    participation = promo_rng.random((W, S, P)) < 0.9
    promo = (chain[:, None, :] & participation)[week_of_day]

    iso_week = np.minimum(dates.isocalendar().week.to_numpy(dtype=int), 52) - 1
    mean = (base_rate[None, :, :]
            * season[iso_week][:, None, :]
            * dow[:, dates.dayofweek].T[:, None, :]
            * np.where(promo, lift[None, None, :], 1.0))
    shape = cfg["dispersion_shape"]
    noisy = mean * dem.gamma(shape, 1.0 / shape, size=mean.shape)
    smooth = dem.poisson(noisy)
    # Intermittent series: rare purchase occasions of more than one unit.
    size = 2.0
    occurs = dem.random(mean.shape) < np.minimum(noisy / size, 1.0)
    lumpy = occurs * (1 + dem.poisson(size - 1.0, size=mean.shape))
    intermittent = base_rate < cfg["intermittent_threshold"]
    demand = np.where(intermittent[None, :, :], lumpy, smooth).astype(np.int64)

    # Network and master data.
    store_dc = np.arange(S) % D
    store_share = base_rate.sum(axis=1) / base_rate.sum()
    stores = pd.DataFrame({
        "store_id": _ids("S", S, 3),
        "dc_id": [f"SYN-DC{d + 1:02d}" for d in store_dc],
        "size_class": np.where(store_share >= np.quantile(store_share, 2 / 3), "LARGE",
                      np.where(store_share >= np.quantile(store_share, 1 / 3), "MEDIUM", "SMALL")),
        "transit_days": master.integers(1, 3, size=S),
    })
    dcs = pd.DataFrame({"dc_id": _ids("DC", D, 2), "stores_served": np.bincount(store_dc, minlength=D)})

    suppliers = pd.DataFrame({
        "supplier_id": _ids("V", J, 3),
        "planned_lead_time_days": master.integers(3, 15, size=J),
        "on_time_probability": master.uniform(0.75, 0.97, size=J).round(3),
        "mean_delay_days": master.uniform(1.5, 5.0, size=J).round(2),
        "short_shipment_probability": master.uniform(0.02, 0.12, size=J).round(3),
    })
    suppliers["planned_lead_time_days"] = np.maximum(np.round(
        suppliers.planned_lead_time_days * cfg["lead_time_multiplier"]), 1).astype(int)
    # Each supplier serves one department; bigger departments get more suppliers.
    dep_names = sorted(prod.department.unique())
    if J < len(dep_names):
        raise ValueError(f"n_suppliers must be at least {len(dep_names)}")
    size_by_dep = prod.department.value_counts()
    quota = {d: 1 for d in dep_names}
    for _ in range(J - len(dep_names)):
        quota[max(dep_names, key=lambda d: size_by_dep[d] / quota[d])] += 1
    owners = [d for d in dep_names for _ in range(quota[d])]
    suppliers.insert(1, "department", owners)
    fresh = suppliers.department.isin(PERISHABLE)
    suppliers.loc[fresh, "planned_lead_time_days"] = (
        1 + suppliers.loc[fresh, "planned_lead_time_days"] // 3)
    product_supplier = np.array(
        [master.choice(np.flatnonzero(suppliers.department.to_numpy() == d)) for d in prod.department])

    chain_daily = base_rate.sum(axis=0)
    case_pack = np.select([chain_daily >= 20, chain_daily >= 8, chain_daily >= 3], [24, 12, 6], 4)
    moq_cases = master.integers(1, 4, size=P)
    perishable = prod.department.isin(PERISHABLE).to_numpy()
    store_rate = np.where(perishable, 0.38, 0.24)
    dc_rate = np.where(perishable, 0.28, 0.18)
    products = pd.DataFrame({
        "product_id": _ids("P", P, 4),
        "department": prod.department,
        "commodity": prod.commodity,
        "brand_type": prod.brand,
        "supplier_id": suppliers.supplier_id.to_numpy()[product_supplier],
        "case_pack": case_pack,
        "min_order_cases": moq_cases,
        "perishable": perishable,
        "list_price": prod.price,
    })

    margin = master.uniform(0.22, 0.42, size=P)
    # A promotion may thin the margin but never sells below cost.
    discount = np.minimum(discount, margin - 0.05).round(3)
    unit_cost = np.round(prod.price.to_numpy() * (1 - margin), 4)
    inflation = 1 + master.uniform(0.0, 0.06, size=P)
    year = np.maximum((dates - start).days.to_numpy(), 0) // 364
    factor = inflation[None, :] ** year[:, None]
    price = np.round(prod.price.to_numpy()[None, :] * factor, 2)
    cost = np.round(unit_cost[None, :] * factor, 4)

    late_days = supply.geometric(1.0 / suppliers.mean_delay_days.to_numpy(), size=(T, J))
    return World(
        dates=dates, warmup=warmup, stores=stores, dcs=dcs, suppliers=suppliers,
        products=products, store_dc=store_dc,
        units_per_line=np.array([deps[d]["units_per_line"] for d in prod.department]), product_supplier=product_supplier,
        demand=demand, promo=promo, lift=lift, discount=discount, dow=dow,
        base_rate=base_rate, price=price, cost=cost, store_rate=store_rate, dc_rate=dc_rate,
        shrink_rate=cfg["shrink_daily_rate"],
        shrink_u=supply.random((T, S, P)),
        dc_shrink_u=supply.random((T, D, P)),
        transit_extra=np.where(supply.random((T, S)) < 0.05, supply.integers(1, 3, size=(T, S)), 0),
        late_u=supply.random((T, J)), late_days=late_days,
        short_u=supply.random((T, D, P)), short_fraction=supply.uniform(0.5, 0.95, size=(T, D, P)),
    )
