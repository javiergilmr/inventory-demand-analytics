import numpy as np
import pandas as pd
import pytest

from inventory_sim import DATA_ORIGIN
from inventory_sim.config import scenario_settings
from inventory_sim.pipeline import generate
from inventory_sim.simulate import _allocate, simulate
from inventory_sim.tables import scenario_tables, shared_tables
from inventory_sim.validate import validate
from inventory_sim.world import build_world

SCENARIOS = ["baseline", "days_of_cover", "high_service", "lean", "promo_aware",
             "censored_forecast", "supplier_disruption"]


def run(world, config, name):
    return simulate(world, *scenario_settings(config, name))


@pytest.fixture
def world(config, profile):
    return build_world(config, profile)


@pytest.mark.parametrize("name", SCENARIOS)
def test_every_scenario_is_consistent(world, config, name):
    tables = scenario_tables(world, run(world, config, name), config, name)
    checks = validate(shared_tables(world), tables)
    assert all(checks.values()), checks


def test_validation_detects_a_broken_balance(world, config):
    tables = scenario_tables(world, run(world, config, "baseline"), config, "baseline")
    tables["daily_inventory_snapshots"].loc[5, "closing_units"] += 1
    checks = validate(shared_tables(world), tables)
    assert not checks["stock_balance"]
    assert not checks["movements_match_snapshots"]


def test_same_seed_reproduces_and_another_seed_differs(config, profile):
    first, second = build_world(config, profile), build_world(config, profile)
    np.testing.assert_array_equal(first.demand, second.demand)
    np.testing.assert_array_equal(run(first, config, "baseline").sales,
                                  run(second, config, "baseline").sales)
    config["world"]["seed"] += 1
    assert (build_world(config, profile).demand != first.demand).any()


def test_demand_is_censored_by_stock(world, config):
    result = run(world, config, "lean")
    assert (result.sales <= world.demand).all()
    assert (result.sales < world.demand).any()


def test_disruption_changes_nothing_before_its_window(world, config):
    base, disrupted = run(world, config, "baseline"), run(world, config, "supplier_disruption")
    before = world.warmup + 60
    np.testing.assert_array_equal(base.sales[:before], disrupted.sales[:before])
    assert (base.dc_receipts != disrupted.dc_receipts).any()


def test_higher_service_level_holds_more_stock(world, config):
    lean, high = run(world, config, "lean"), run(world, config, "high_service")
    assert high.store_closing.sum() > lean.store_closing.sum()


def test_promotions_raise_demand_and_never_sell_below_cost(world):
    assert world.demand[world.promo].mean() > world.demand[~world.promo].mean()
    assert (world.price * (1 - world.discount) > world.cost).all()


def test_allocation_shares_scarce_cases():
    request = np.array([[5, 1], [3, 1], [2, 0]])
    given = _allocate(request, np.array([4, 10]))
    assert given[:, 0].sum() == 4 and (given[:, 0] <= request[:, 0]).all()
    np.testing.assert_array_equal(given[:, 1], request[:, 1])


def test_every_written_table_is_labelled_as_simulated(config, profile, tmp_path):
    generate(config, profile, tmp_path, scenarios=["baseline"], log=lambda _: None)
    files = list(tmp_path.rglob("*.parquet"))
    assert len(files) == 19
    for path in files:
        assert set(pd.read_parquet(path, columns=["data_origin"]).data_origin) <= {DATA_ORIGIN}
    assert "SIMULATED" in (tmp_path / "SIMULATED_DATA_NOTICE.txt").read_text()


def test_unknown_override_is_rejected(config):
    config["scenarios"]["lean"]["policy"] = {"service_zz": 1}
    with pytest.raises(KeyError):
        scenario_settings(config, "lean")
