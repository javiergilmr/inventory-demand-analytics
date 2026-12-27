"""How closely does synthetic potential demand reproduce the source patterns?

Source volumes come from a household panel, so the synthetic demand is first
thinned by 1/demand_scale to panel volume before intermittency is compared.
"""

import numpy as np
import pandas as pd

from . import NOTICE
from .patterns import pattern_stats
from .world import build_world

# Below this many promoted units in the source, a lift is noise and is not scored.
MIN_PROMO_UNITS = 30

# Tolerances were fixed before the first run; change them only with a stated reason.
TOLERANCES = {
    "weekly_seasonality_mae": 0.10,
    "weekday_profile_mae": 0.05,
    "promo_lift_relative": 0.20,
    "zero_week_share": 0.05,
    "units_per_selling_week_relative": 0.20,
    "size_cv2_relative": 0.20,
    "top20_product_share": 0.05,
    "store_share": 0.02,
    "promo_week_share": 0.03,
}


def synthetic_stats(world, demand_scale, seed=0):
    """Volume-dependent statistics at panel volume; indices and ratios at full volume."""
    full = _stats(world, 1.0, seed)
    thinned = _stats(world, 1.0 / demand_scale, seed)
    return {**thinned, "departments": full["departments"]}


def _stats(world, keep, seed):
    w = world.warmup
    weeks = world.days // 7
    demand = world.demand[w:w + weeks * 7]
    demand = np.random.default_rng([seed, 11]).binomial(demand, min(1.0, keep))
    _, S, P = demand.shape
    units = demand.reshape(weeks, 7, S, P).sum(axis=1)
    promo = world.promo[w:w + weeks * 7:7]
    iso = np.minimum(world.dates[w:w + weeks * 7:7].isocalendar().week.to_numpy(dtype=int), 52)
    k, s, p = (a.ravel() for a in np.indices((weeks, S, P)))
    department = world.products.department.to_numpy()
    weekly = pd.DataFrame({
        "PRODUCT_ID": p, "STORE_ID": s, "WEEK_NO": iso[k], "QUANTITY": units.ravel(),
        "promo": promo.ravel().astype(int), "DEPARTMENT": department[p],
    })
    by_day = demand.sum(axis=1)  # (days, P)
    d, p = (a.ravel() for a in np.indices(by_day.shape))
    daily = pd.DataFrame({
        "DEPARTMENT": department[p], "weekday": world.dates[w:][d].dayofweek,
        "QUANTITY": by_day.ravel(),
    })
    return pattern_stats(weekly, daily)


def compare_patterns(source, synthetic):
    """One row per check. 'kind' says whether the pattern was an input or emerges."""
    names = sorted(source["departments"])
    weight = np.array([source["departments"][n]["units"] for n in names])
    weight = weight / weight.sum()

    def profile_error(key):
        errors = [np.abs(np.array(source["departments"][n][key])
                         - np.array(synthetic["departments"][n][key])).mean() for n in names]
        return float(np.dot(weight, errors))

    rows = []

    def add(check, kind, src, syn, error, tolerance_key):
        tolerance = TOLERANCES[tolerance_key]
        rows.append({"check": check, "kind": kind, "source": src, "synthetic": syn,
                     "error": error, "tolerance": tolerance, "within": bool(error <= tolerance)})

    add("weekly seasonality (mean abs. error of index)", "input", None, None,
        profile_error("week_index"), "weekly_seasonality_mae")
    add("weekday profile (mean abs. error of index)", "input", None, None,
        profile_error("dow_index"), "weekday_profile_mae")
    for n in names:
        src = source["departments"][n]["promo_lift"]
        syn = synthetic["departments"][n]["promo_lift"]
        if source["departments"][n]["promo_units"] < MIN_PROMO_UNITS:
            rows.append({"check": f"promotion lift, {n}", "kind": "input", "source": src,
                         "synthetic": syn, "error": None, "tolerance": None, "within": None})
            continue
        add(f"promotion lift, {n}", "input", src, syn, abs(syn / src - 1), "promo_lift_relative")
    for key, label, kind, relative in (
        ("promo_week_share", "share of product-store-weeks on promotion", "input", False),
        ("zero_week_share", "share of weeks without sales", "emergent", False),
        ("units_per_selling_week", "units per selling week", "emergent", True),
        ("size_cv2", "variability of selling weeks (median CV^2)", "emergent", True),
        ("top20_product_share", "volume share of top 20% products", "emergent", False),
    ):
        src, syn = source[key], synthetic[key]
        error = abs(syn / src - 1) if relative else abs(syn - src)
        add(label, kind, src, syn, error, key + "_relative" if relative else key)
    add("store volume shares (largest abs. difference)", "input", None, None,
        float(np.max(np.abs(np.subtract(source["store_shares"], synthetic["store_shares"])))),
        "store_share")
    return pd.DataFrame(rows)


def fidelity(config, profile):
    if "reference" not in profile:
        raise ValueError("profile has no reference statistics: run calibrate again")
    world = build_world(config, profile)
    scale = config["world"]["demand_scale"]
    synthetic = synthetic_stats(world, scale, config["world"]["seed"])
    return compare_patterns(profile["reference"], synthetic)


def report_markdown(table):
    def number(value):
        return "" if pd.isna(value) else f"{value:.3f}"

    lines = [
        "# Fidelity report", "", NOTICE, "",
        f"{int(table.within.eq(True).sum())} of {int(table.within.notna().sum())} scored checks are "
        f"within tolerance; {int(table.within.isna().sum())} have too little source data to score.", "",
        "`input` patterns are used to generate demand, so matching them shows the generator "
        "applies them correctly. `emergent` patterns are not imposed directly and are the "
        "stronger test. Both are compared with the same data used for calibration "
        "(no hold-out period).", "",
        "| Check | Kind | Source | Synthetic | Error | Tolerance | Result |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for row in table.itertuples():
        result = ("not scored" if pd.isna(row.within)
                  else "within" if row.within else "**outside**")
        lines.append(f"| {row.check} | {row.kind} | {number(row.source)} | {number(row.synthetic)} "
                     f"| {number(row.error)} | {number(row.tolerance)} | {result} |")
    return "\n".join(lines) + "\n"
