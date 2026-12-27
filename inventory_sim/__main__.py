import argparse
from pathlib import Path

from . import NOTICE
from .calibrate import calibrate, load_profile, save_profile
from .config import load_config
from .fidelity import fidelity, report_markdown as fidelity_markdown
from .pipeline import compare, generate
from .sensitivity import report_markdown as sensitivity_markdown, run_sensitivity


def main(argv=None):
    parser = argparse.ArgumentParser(prog="inventory_sim", description=NOTICE)
    parser.add_argument("--config", default="config/default.toml")
    parser.add_argument("--profile", default="data/calibration/profile.json")
    sub = parser.add_subparsers(dest="command", required=True)
    cal = sub.add_parser("calibrate", help="aggregate the source dataset into a profile")
    cal.add_argument("--source", required=True, help="dunnhumby Complete Journey CSV folder")
    gen = sub.add_parser("generate", help="simulate scenarios and write all tables")
    gen.add_argument("--output", default="output/default")
    gen.add_argument("--format", choices=["parquet", "csv"], default="parquet")
    gen.add_argument("--scenarios", nargs="+")
    cmp_ = sub.add_parser("compare", help="KPIs over several seeds, no tables written")
    cmp_.add_argument("--seeds", type=int, default=5)
    cmp_.add_argument("--scenarios", nargs="+")
    cmp_.add_argument("--output", default="output/replications.csv")
    fid = sub.add_parser("fidelity", help="compare synthetic demand patterns with the source")
    fid.add_argument("--output", default="output/fidelity")
    sen = sub.add_parser("sensitivity", help="test conclusions against changed assumptions")
    sen.add_argument("--seeds", type=int, default=3)
    sen.add_argument("--output", default="output/sensitivity")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    world = config["world"]
    print(NOTICE)
    if args.command == "calibrate":
        profile = calibrate(args.source, world["n_stores"], world["n_products"], world["seed"])
        save_profile(profile, args.profile)
        print(f"profile written to {args.profile}")
        return
    profile = load_profile(args.profile)
    shape = (len(profile["pair_weekly_units"]), len(profile["products"]))
    if shape != (world["n_stores"], world["n_products"]):
        parser.error(f"profile has {shape[0]} stores x {shape[1]} products, "
                     f"config asks for {world['n_stores']} x {world['n_products']}: recalibrate")
    if args.command == "fidelity":
        table = fidelity(config, profile)
        out = Path(args.output)
        out.mkdir(parents=True, exist_ok=True)
        table.to_csv(out / "fidelity.csv", index=False)
        (out / "report.md").write_text(fidelity_markdown(table), encoding="utf-8")
        print(fidelity_markdown(table))
        return
    if args.command == "sensitivity":
        seeds = [world["seed"] + i for i in range(args.seeds)]
        detail, conclusions = run_sensitivity(config, profile, seeds)
        out = Path(args.output)
        out.mkdir(parents=True, exist_ok=True)
        detail.to_csv(out / "results.csv", index=False)
        conclusions.to_csv(out / "conclusions.csv", index=False)
        report = sensitivity_markdown(detail, conclusions, NOTICE)
        (out / "report.md").write_text(report, encoding="utf-8")
        print(report)
        return
    columns = ["fill_rate", "store_in_stock_rate", "lost_margin", "avg_inventory_value",
               "holding_cost", "total_relevant_cost"]
    if args.command == "generate":
        table = generate(config, profile, args.output, args.scenarios, args.format)
        print(table.set_index("scenario")[columns].round(3).to_string())
    else:
        seeds = [world["seed"] + i for i in range(args.seeds)]
        table = compare(config, profile, seeds, args.scenarios)
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        table.to_csv(args.output, index=False)
        print(table.groupby("scenario", sort=False)[columns].agg(["mean", "std"]).T
              .round(3).to_string())
    print("\nAll figures above are SIMULATED.")


if __name__ == "__main__":
    main()
