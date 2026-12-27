"""A small fabricated profile, so the tests never need the source dataset."""

import copy
from pathlib import Path

import numpy as np
import pytest

from inventory_sim.config import load_config

ROOT = Path(__file__).resolve().parents[1]
N_STORES, N_PRODUCTS = 4, 12


@pytest.fixture(scope="session")
def profile():
    rng = np.random.default_rng(1)
    department = {
        "week_index": (1 + 0.1 * np.sin(np.arange(52) / 52 * 2 * np.pi)).tolist(),
        "dow_index": [0.9, 0.9, 0.9, 0.95, 1.1, 1.25, 1.0],
        "promo_lift": 2.0,
        "promo_frequency": 0.15,
        "promo_discount": 0.25,
        "units_per_line": 1.4,
    }
    names = ["GROCERY", "PRODUCE"]
    return {
        "departments": {name: department for name in names},
        "products": [
            {"department": names[i % 2], "commodity": f"TEST {i}", "brand": "National",
             "price": float(1 + i % 5)}
            for i in range(N_PRODUCTS)
        ],
        "pair_weekly_units": rng.gamma(0.8, 0.12, size=(N_STORES, N_PRODUCTS)).tolist(),
    }


@pytest.fixture
def config():
    cfg = copy.deepcopy(load_config(ROOT / "config" / "default.toml"))
    cfg["world"].update(n_stores=N_STORES, n_products=N_PRODUCTS, n_suppliers=4, days=150,
                        warmup_days=28)
    cfg["scenarios"]["supplier_disruption"]["supply"].update(
        disruption_start_day=60, disruption_end_day=120)
    return cfg
