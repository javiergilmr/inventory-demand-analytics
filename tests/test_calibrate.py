import numpy as np
import pandas as pd

from inventory_sim.calibrate import calibrate
from inventory_sim.patterns import dow_index, promo_lift, weekday_shift


def test_lift_is_measured_within_product_and_store():
    weekly = pd.DataFrame({
        "PRODUCT_ID": [1, 1, 2, 2], "STORE_ID": [1, 1, 1, 1],
        "promo": [0, 1, 0, 0], "QUANTITY": [10, 20, 1, 1],
    })
    assert promo_lift(weekly) == 2.0


def test_calibration_keeps_no_source_identifiers(tmp_path):
    rng = np.random.default_rng(3)
    n = 6000
    pd.DataFrame({
        "DAY": rng.integers(113, 700, n), "WEEK_NO": rng.integers(17, 102, n),
        "STORE_ID": rng.choice([901, 902], n), "PRODUCT_ID": rng.integers(5000, 5030, n),
        "QUANTITY": rng.integers(1, 4, n), "SALES_VALUE": 2.0,
        "RETAIL_DISC": -0.5, "COUPON_MATCH_DISC": 0.0,
    }).to_csv(tmp_path / "transaction_data.csv", index=False)
    pd.DataFrame({
        "PRODUCT_ID": range(5000, 5030), "DEPARTMENT": "GROCERY",
        "COMMODITY_DESC": "SOUP", "BRAND": "Private",
    }).to_csv(tmp_path / "product.csv", index=False)
    pd.DataFrame({
        "PRODUCT_ID": rng.integers(5000, 5030, 500), "STORE_ID": 901,
        "WEEK_NO": rng.integers(17, 102, 500),
    }).to_csv(tmp_path / "causal_data.csv", index=False)

    profile = calibrate(tmp_path, n_stores=2, n_products=12, seed=0)
    assert np.array(profile["pair_weekly_units"]).shape == (2, 12)
    assert len(profile["departments"]["GROCERY"]["week_index"]) == 52
    assert set(profile["products"][0]) == {"department", "commodity", "brand", "price"}


def test_weekday_rotation_is_shared_between_departments():
    total = pd.Series([1, 1, 1, 1, 2, 9, 3])
    friday_heavy = pd.Series([1, 1, 1, 1, 9, 2, 3])
    shift = weekday_shift(total)
    assert dow_index(total, shift).argmax() == 5
    assert dow_index(friday_heavy, shift).argmax() == 4
