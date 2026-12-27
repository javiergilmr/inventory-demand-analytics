import tomllib
from pathlib import Path


def load_config(path):
    with open(Path(path), "rb") as fh:
        return tomllib.load(fh)


def scenario_settings(config, name):
    """Return (policy, supply) for a scenario: defaults overridden by the scenario."""
    if name not in config["scenarios"]:
        raise KeyError(f"unknown scenario {name!r}; available: {', '.join(config['scenarios'])}")
    scenario = config["scenarios"][name]
    merged = []
    for section in ("policy", "supply"):
        overrides = scenario.get(section, {})
        unknown = set(overrides) - set(config[section])
        if unknown:
            raise KeyError(f"scenario {name!r} sets unknown {section} keys: {sorted(unknown)}")
        merged.append({**config[section], **overrides})
    policy = merged[0]
    if policy["type"] not in ("safety_stock", "days_of_cover"):
        raise ValueError(f"unknown policy type {policy['type']!r}")
    if policy["demand_signal"] not in ("sales_instock", "sales_raw"):
        raise ValueError(f"unknown demand_signal {policy['demand_signal']!r}")
    return merged[0], merged[1]
