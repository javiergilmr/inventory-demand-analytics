"""Do the scenario conclusions survive changes to the invented assumptions?"""

import copy

import pandas as pd

from .pipeline import compare

# Claims made from the default run: (label, column, scenario, relation, scenario)
CONCLUSIONS = [
    ("higher z serves more demand", "fill_rate", "high_service", ">", "baseline"),
    ("lower z serves less demand", "fill_rate", "lean", "<", "baseline"),
    ("knowing promotions serves more demand", "fill_rate", "promo_aware", ">", "baseline"),
    ("knowing promotions costs less", "total_relevant_cost", "promo_aware", "<", "baseline"),
    ("supplier disruption serves less demand", "fill_rate", "supplier_disruption", "<", "baseline"),
    ("ignoring censoring serves less demand", "fill_rate", "censored_forecast", "<", "baseline"),
    ("days of cover is cheaper than baseline", "total_relevant_cost", "days_of_cover", "<",
     "baseline"),
    ("days of cover serves less than baseline", "fill_rate", "days_of_cover", "<", "baseline"),
]


def _with_cost_weights(table, holding=1.0, ordering=1.0, lost=1.0):
    """Costs do not steer the policies, so they can be re-weighted without re-simulating."""
    out = table.copy()
    out["total_relevant_cost"] = (holding * out.holding_cost + ordering * out.ordering_cost
                                  + lost * out.lost_margin)
    return out


def run_sensitivity(config, profile, seeds, log=print):
    """Return (per seed and variant results, conclusions table)."""
    results = {}
    log("variant base")
    base = compare(config, profile, seeds, log=lambda _: None)
    results["base"] = base
    for name, weights in config["sensitivity"]["costs"].items():
        results[name] = _with_cost_weights(base, **weights)
    for name, overrides in config["sensitivity"]["world"].items():
        unknown = set(overrides) - set(config["world"])
        if unknown:
            raise KeyError(f"sensitivity variant {name!r}: unknown world keys {sorted(unknown)}")
        log(f"variant {name}")
        variant = copy.deepcopy(config)
        variant["world"].update(overrides)
        results[name] = compare(variant, profile, seeds, log=lambda _: None)

    detail = pd.concat([t.assign(variant=name) for name, t in results.items()], ignore_index=True)
    rows = []
    for variant, table in results.items():
        means = table.groupby("scenario", sort=False).mean(numeric_only=True)
        for label, column, left, relation, right in CONCLUSIONS:
            if left not in means.index or right not in means.index:
                continue
            pivot = table.pivot(index="seed", columns="scenario", values=column)
            diff = pivot[left] - pivot[right]
            wins = diff > 0 if relation == ">" else diff < 0
            rows.append({"variant": variant, "conclusion": label,
                         "mean_difference": float(diff.mean()),
                         "seeds_holding": int(wins.sum()), "seeds": len(diff),
                         "holds": bool(diff.mean() > 0 if relation == ">" else diff.mean() < 0)})
    return detail, pd.DataFrame(rows)


def report_markdown(detail, conclusions, notice):
    variants = list(dict.fromkeys(conclusions.variant))
    lines = [
        "# Sensitivity report", "", notice, "",
        "Each variant changes one assumption. A conclusion holds in a variant when the mean "
        "paired difference over the seeds keeps its sign; the cell also shows in how many seeds "
        "it does.", "",
        "| Conclusion | " + " | ".join(variants) + " |",
        "|---|" + "---|" * len(variants),
    ]
    for label, part in conclusions.groupby("conclusion", sort=False):
        part = part.set_index("variant")
        cells = [f"{'yes' if part.holds[v] else '**NO**'} {part.seeds_holding[v]}/{part.seeds[v]}"
                 for v in variants]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    cost = detail.groupby(["variant", "scenario"], sort=False).total_relevant_cost.mean()
    lines += ["", "## Cheapest scenario per variant", "", "| Variant | Scenario |", "|---|---|"]
    lines += [f"| {v} | `{cost.loc[v].idxmin()}` |" for v in variants]
    return "\n".join(lines) + "\n"
