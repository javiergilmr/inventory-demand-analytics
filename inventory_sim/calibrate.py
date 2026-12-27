"""Turn the source dataset into an aggregated calibration profile.

The profile holds rates and indices only: no households, baskets or source IDs.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .patterns import dow_index, pattern_stats, promo_lift, week_index, weekday_shift

DEPARTMENTS = [
    "GROCERY", "DRUG GM", "PRODUCE", "MEAT-PCKGD", "MEAT",
    "DELI", "PASTRY", "NUTRITION", "SEAFOOD-PCKGD",
]
# The first weeks are the panel ramping up and the last one is partial.
FIRST_WEEK, LAST_WEEK = 17, 101
# Share of the assortment drawn from each velocity tercile (fast, medium, slow).
VELOCITY_MIX = (0.40, 0.35, 0.25)


def _promotions(source_dir, products, stores, chunksize=2_000_000):
    """Rows of causal_data (promoted product-store-weeks) for the selected assortment."""
    parts = []
    for chunk in pd.read_csv(
        source_dir / "causal_data.csv",
        usecols=["PRODUCT_ID", "STORE_ID", "WEEK_NO"],
        chunksize=chunksize,
    ):
        keep = chunk.PRODUCT_ID.isin(products) & chunk.STORE_ID.isin(stores)
        parts.append(chunk[keep])
    return pd.concat(parts, ignore_index=True).drop_duplicates()


def calibrate(source_dir, n_stores, n_products, seed=0):
    source_dir = Path(source_dir)
    rng = np.random.default_rng(seed)
    tx = pd.read_csv(
        source_dir / "transaction_data.csv",
        usecols=["DAY", "WEEK_NO", "STORE_ID", "PRODUCT_ID", "QUANTITY", "SALES_VALUE",
                 "RETAIL_DISC", "COUPON_MATCH_DISC"],
    )
    product = pd.read_csv(source_dir / "product.csv")
    product = product[product.DEPARTMENT.isin(DEPARTMENTS)]
    tx = tx[tx.QUANTITY.between(1, 50) & (tx.SALES_VALUE > 0)]
    tx = tx[tx.WEEK_NO.between(FIRST_WEEK, LAST_WEEK)]
    tx = tx.merge(product[["PRODUCT_ID", "DEPARTMENT", "COMMODITY_DESC", "BRAND"]], on="PRODUCT_ID")
    n_weeks = LAST_WEEK - FIRST_WEEK + 1

    stores = tx.groupby("STORE_ID").size().nlargest(n_stores).index.to_numpy()
    local = tx[tx.STORE_ID.isin(stores)]

    stats = local.groupby("PRODUCT_ID").agg(units=("QUANTITY", "sum"), weeks=("WEEK_NO", "nunique"))
    stats = stats[stats.weeks >= 10].sort_values("units", ascending=False, kind="stable")
    if len(stats) < n_products:
        raise ValueError(f"only {len(stats)} eligible products; lower n_products")
    terciles = np.array_split(stats.index.to_numpy(), 3)
    counts = [int(round(n_products * share)) for share in VELOCITY_MIX[:2]]
    counts.append(n_products - sum(counts))
    chosen = []
    for pool, count in zip(terciles, counts):
        chosen.extend(rng.choice(pool, size=min(count, len(pool)), replace=False))
    chosen = np.sort(np.array(chosen))
    local = local[local.PRODUCT_ID.isin(chosen)].copy()

    # Observed store-product weekly rate, shrunk toward product rate x store share.
    pair = local.pivot_table(index="STORE_ID", columns="PRODUCT_ID", values="QUANTITY",
                             aggfunc="sum", fill_value=0)
    pair = pair.reindex(index=stores, columns=chosen, fill_value=0).to_numpy(dtype=float)
    store_share = pair.sum(axis=1) / pair.sum()
    expected = np.outer(store_share, pair.sum(axis=0))
    pair_rate = (pair + expected) / 2 / n_weeks

    # Shelf price before loyalty and coupon-match discounts (both stored as negatives).
    local["shelf_price"] = (
        local.SALES_VALUE - local.RETAIL_DISC - local.COUPON_MATCH_DISC) / local.QUANTITY

    promo = _promotions(source_dir, set(chosen), set(stores))
    weekly = local.groupby(["PRODUCT_ID", "STORE_ID", "WEEK_NO"]).QUANTITY.sum()
    grid = pd.MultiIndex.from_product(
        [chosen, stores, range(FIRST_WEEK, LAST_WEEK + 1)],
        names=["PRODUCT_ID", "STORE_ID", "WEEK_NO"])
    weekly = weekly.reindex(grid, fill_value=0).reset_index()
    weekly = weekly.merge(promo.assign(promo=1), how="left",
                          on=["PRODUCT_ID", "STORE_ID", "WEEK_NO"])
    weekly["promo"] = weekly.promo.fillna(0).astype(int)
    info = local.drop_duplicates("PRODUCT_ID").set_index("PRODUCT_ID")
    weekly["DEPARTMENT"] = weekly.PRODUCT_ID.map(info.DEPARTMENT)
    local = local.merge(weekly[["PRODUCT_ID", "STORE_ID", "WEEK_NO", "promo"]],
                        on=["PRODUCT_ID", "STORE_ID", "WEEK_NO"])

    all_stores = tx.groupby("WEEK_NO").STORE_ID.nunique()
    shift = weekday_shift(tx.groupby(tx.DAY % 7).QUANTITY.sum())
    departments = {}
    for name in sorted(info.DEPARTMENT.unique()):
        dep_all = tx[tx.DEPARTMENT == name]
        dep_weekly = weekly[weekly.DEPARTMENT == name]
        lift = promo_lift(dep_weekly)
        dep_local = local[local.DEPARTMENT == name]
        depth = 1 - (dep_local.SALES_VALUE / dep_local.QUANTITY / dep_local.shelf_price)
        depth = depth[(dep_local.promo == 1) & (depth > 0.01)]
        departments[name] = {
            "week_index": week_index(
                dep_all.groupby("WEEK_NO").QUANTITY.sum() / all_stores).round(4).tolist(),
            "dow_index": dow_index(
                dep_all.groupby(dep_all.DAY % 7).QUANTITY.sum(), shift).round(4).tolist(),
            "promo_lift": round(float(np.clip(lift, 1.15, 3.5)), 3),
            "promo_frequency": round(float(np.clip(dep_weekly.promo.mean(), 0.03, 0.25)), 3),
            "promo_discount": round(float(np.clip(depth.median() if len(depth) else 0.2,
                                                  0.08, 0.45)), 3),
            "units_per_line": round(float(dep_local.QUANTITY.mean()), 3),
        }

    # Patterns of the selected assortment, for the fidelity report.
    daily = local.assign(weekday=(local.DAY % 7 + shift) % 7)
    reference = pattern_stats(weekly, daily[["DEPARTMENT", "weekday", "QUANTITY"]])

    price = local.groupby("PRODUCT_ID").shelf_price.median()
    products = [
        {
            "department": info.DEPARTMENT[p],
            "commodity": info.COMMODITY_DESC[p],
            "brand": info.BRAND[p],
            "price": round(float(max(price[p], 0.25)), 2),
        }
        for p in chosen
    ]
    return {
        "source": "dunnhumby The Complete Journey (aggregated, used only as a pattern reference)",
        "weeks_used": [FIRST_WEEK, LAST_WEEK],
        "departments": departments,
        "products": products,
        "pair_weekly_units": pair_rate.round(5).tolist(),
        "reference": reference,
    }


def save_profile(profile, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(profile, indent=1), encoding="utf-8")


def load_profile(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))
