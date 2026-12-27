"""Orchestration: build the world, run scenarios, validate and write."""

import hashlib
import json
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from . import DATA_ORIGIN, NOTICE, __version__
from .config import scenario_settings
from .metrics import scenario_metrics
from .simulate import simulate
from .tables import scenario_tables, shared_tables
from .validate import validate
from .world import build_world


def write_table(frame, directory, name, file_format="parquet"):
    """Write one table, stamped so it cannot be mistaken for operational data."""
    directory.mkdir(parents=True, exist_ok=True)
    frame = frame.copy()
    frame["data_origin"] = pd.Categorical([DATA_ORIGIN] * len(frame))
    if file_format == "csv":
        frame.to_csv(directory / f"{name}.csv", index=False)
        return
    table = pa.Table.from_pandas(frame, preserve_index=False)
    metadata = {**(table.schema.metadata or {}), b"data_origin": DATA_ORIGIN.encode(),
                b"notice": NOTICE.encode()}
    pq.write_table(table.replace_schema_metadata(metadata), directory / f"{name}.parquet",
                   compression="zstd")


def generate(config, profile, output_dir, scenarios=None, file_format="parquet", log=print):
    output_dir = Path(output_dir)
    scenarios = list(scenarios or config["scenarios"])
    settings = {name: scenario_settings(config, name) for name in scenarios}
    world = build_world(config, profile)
    shared = shared_tables(world)
    for name, frame in shared.items():
        write_table(frame, output_dir / "shared", name, file_format)

    rows, checks = [], {}
    for name in scenarios:
        log(f"scenario {name}")
        policy, supply = settings[name]
        result = simulate(world, policy, supply)
        tables = scenario_tables(world, result, config, name)
        checks[name] = validate(shared, tables)
        failed = [c for c, ok in checks[name].items() if not ok]
        if failed:
            raise RuntimeError(f"scenario {name}: consistency checks failed: {failed}")
        for table_name, frame in tables.items():
            write_table(frame, output_dir / "scenarios" / name, table_name, file_format)
        rows.append({"scenario": name, **scenario_metrics(world, result, supply),
                     "data_origin": DATA_ORIGIN})

    comparison = pd.DataFrame(rows)
    comparison.to_csv(output_dir / "scenario_comparison.csv", index=False)
    manifest = {
        "data_origin": DATA_ORIGIN,
        "notice": NOTICE,
        "generator_version": __version__,
        "seed": config["world"]["seed"],
        "config_sha256": _digest(config),
        "calibration_sha256": _digest(profile),
        "scenarios": {n: {"policy": settings[n][0], "supply": settings[n][1]} for n in scenarios},
        "consistency_checks": checks,
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (output_dir / "SIMULATED_DATA_NOTICE.txt").write_text(NOTICE + "\n", encoding="utf-8")
    return comparison


def compare(config, profile, seeds, scenarios=None, log=print):
    """Replicate scenarios over several seeds. Returns one row per seed and scenario."""
    scenarios = list(scenarios or config["scenarios"])
    rows = []
    for seed in seeds:
        log(f"seed {seed}")
        seeded = {**config, "world": {**config["world"], "seed": seed}}
        world = build_world(seeded, profile)
        for name in scenarios:
            policy, supply = scenario_settings(seeded, name)
            result = simulate(world, policy, supply)
            rows.append({"seed": seed, "scenario": name,
                         **scenario_metrics(world, result, supply), "data_origin": DATA_ORIGIN})
    return pd.DataFrame(rows)


def _digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()
