import copy

from inventory_sim.fidelity import compare_patterns, report_markdown, synthetic_stats
from inventory_sim.sensitivity import run_sensitivity
from inventory_sim.world import build_world


def test_fidelity_of_a_dataset_with_itself_is_exact(config, profile):
    stats = synthetic_stats(build_world(config, profile), demand_scale=10)
    table = compare_patterns(stats, stats)
    assert table.within.all() and (table.error == 0).all()
    assert "SIMULATED" in report_markdown(table)


def test_fidelity_flags_a_distorted_pattern(config, profile):
    stats = synthetic_stats(build_world(config, profile), demand_scale=10)
    other = copy.deepcopy(stats)
    other["zero_week_share"] += 0.2
    table = compare_patterns(stats, other).set_index("check")
    assert not table.within["share of weeks without sales"]


def test_sensitivity_reweights_costs_and_rebuilds_worlds(config, profile):
    config["sensitivity"] = {"costs": {"lost_x3": {"lost": 3.0}},
                             "world": {"long_lead": {"lead_time_multiplier": 1.5}}}
    detail, conclusions = run_sensitivity(config, profile, [1], log=lambda _: None)
    assert set(conclusions.variant) == {"base", "lost_x3", "long_lead"}
    keyed = detail.set_index(["variant", "scenario"])
    base, weighted = keyed.loc["base"], keyed.loc["lost_x3"]
    assert (weighted.sales_units == base.sales_units).all()
    assert (weighted.total_relevant_cost >= base.total_relevant_cost).all()
