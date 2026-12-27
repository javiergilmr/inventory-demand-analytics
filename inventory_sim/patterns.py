"""Demand patterns measured identically on source and synthetic data."""

import numpy as np
import pandas as pd


def week_index(units_by_week):
    """52-week seasonal index, smoothed with a circular 5-week mean. Index: week numbers from 1."""
    position = (units_by_week.index.to_numpy() - 1) % 52
    folded = pd.Series(units_by_week.to_numpy(), index=position).groupby(level=0).mean()
    folded = folded.reindex(range(52)).fillna(folded.mean()).to_numpy()
    padded = np.concatenate([folded[-2:], folded, folded[:2]])
    smooth = np.convolve(padded, np.ones(5) / 5, mode="valid")
    return smooth / smooth.mean()


def weekday_shift(units_by_day_mod):
    """Rotation that puts the busiest source day on Saturday (Monday is 0).

    One rotation is shared by all departments, so their differences survive.
    """
    values = units_by_day_mod.reindex(range(7)).fillna(0).to_numpy()
    return 5 - int(values.argmax())


def dow_index(units_by_day_mod, shift=0):
    values = units_by_day_mod.reindex(range(7)).fillna(0).to_numpy(dtype=float)
    values = np.roll(values, shift)
    return values / values.mean()


def promo_lift(weekly):
    """Promoted vs. regular weekly units, compared within the same product and store.

    Comparing across pairs would credit promotions with the popularity of the
    products that tend to be promoted.
    """
    pair = ["PRODUCT_ID", "STORE_ID"]
    regular = weekly[weekly.promo == 0].groupby(pair).QUANTITY.mean()
    promoted = weekly[weekly.promo == 1].groupby(pair).QUANTITY.agg(["sum", "size"])
    both = promoted.join(regular.rename("regular"), how="inner")
    expected = (both.regular * both["size"]).sum()
    return float(both["sum"].sum() / expected) if expected > 0 else 1.5


def pattern_stats(weekly, daily):
    """Summarize demand patterns.

    weekly: one row per product-store-week (PRODUCT_ID, STORE_ID, WEEK_NO, QUANTITY,
    promo, DEPARTMENT), zero weeks included.
    daily: units by DEPARTMENT and weekday (0-6, already aligned so Monday is 0).
    """
    selling = weekly[weekly.QUANTITY > 0]
    by_pair = selling.groupby(["PRODUCT_ID", "STORE_ID"]).QUANTITY.agg(["mean", "std", "size"])
    repeated = by_pair[by_pair["size"] >= 5]
    by_product = weekly.groupby("PRODUCT_ID").QUANTITY.sum().sort_values(ascending=False)
    by_store = weekly.groupby("STORE_ID").QUANTITY.sum().sort_values(ascending=False)
    departments = {}
    for name, part in weekly.groupby("DEPARTMENT"):
        departments[name] = {
            "units": float(part.QUANTITY.sum()),
            "week_index": week_index(part.groupby("WEEK_NO").QUANTITY.sum()).round(4).tolist(),
            "dow_index": dow_index(daily[daily.DEPARTMENT == name]
                                   .groupby("weekday").QUANTITY.sum()).round(4).tolist(),
            "promo_lift": round(promo_lift(part), 4),
            "promo_units": float(part.QUANTITY[part.promo == 1].sum()),
        }
    return {
        "zero_week_share": float((weekly.QUANTITY == 0).mean()),
        "units_per_selling_week": float(selling.QUANTITY.mean()),
        "size_cv2": float(((repeated["std"] / repeated["mean"]) ** 2).median()),
        "top20_product_share": float(
            by_product.head(int(np.ceil(len(by_product) * 0.2))).sum() / by_product.sum()),
        "store_shares": (by_store / by_store.sum()).round(5).tolist(),
        "promo_week_share": float(weekly.promo.mean()),
        "departments": departments,
    }
