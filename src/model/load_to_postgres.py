"""
load_to_postgres.py

Loads the processed CSVs into the dc schema, in dependency order, with
validation before each insert.

    python src/model/load_to_postgres.py --src data/processed

Requires DATABASE_URL in the environment or in a .env file. Run
sql/01_schema.sql first; this script does not create tables.

Why validation lives here and not in the database: a foreign key violation
tells you a row failed, not which assumption broke. The checks below fail with
a message that names the modeling invariant, so a bad ingest is diagnosable
without reading a stack trace.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys

import pandas as pd
import psycopg
from dotenv import load_dotenv


# Load order matters: dimensions before the facts that reference them.
LOAD_ORDER = [
    ("dim_year",             "dim_year.csv"),
    ("dim_fuel",             "dim_fuel.csv"),
    ("dim_cooling_tech",     "dim_cooling_tech.csv"),
    ("dim_region",           "dim_region.csv"),
    ("dim_water_basin",      "dim_water_basin.csv"),
    ("dim_scenario",         "dim_scenario.csv"),
    ("bridge_region_basin",  "bridge_region_basin.csv"),
    ("fact_grid_emissions",  "fact_grid_emissions.csv"),
    ("fact_resource_mix",    "fact_resource_mix.csv"),
    ("fact_electricity_price", "fact_electricity_price.csv"),
    ("fact_climate",         "fact_climate.csv"),
    ("fact_grid_load",       "fact_grid_load.csv"),
]

TOLERANCE = 1e-4


def check_invariants(src: Path) -> list[str]:
    """Return a list of human-readable invariant failures. Empty means clean."""
    errors: list[str] = []

    # Resource mix shares must sum to 1.0 per region-year.
    path = src / "fact_resource_mix.csv"
    if path.exists():
        mix = pd.read_csv(path)
        sums = mix.groupby(["region_key", "year_key"])["generation_pct"].sum()
        bad = sums[(sums - 1.0).abs() > TOLERANCE]
        if len(bad):
            errors.append(
                f"Resource mix shares do not sum to 1.0 for {len(bad)} "
                f"region-year combinations. Worst: {bad.abs().sub(1).idxmax()} "
                f"at {bad.iloc[bad.abs().sub(1).argmax()]:.6f}"
            )

    # Basin area weights must sum to 1.0 per region.
    path = src / "bridge_region_basin.csv"
    if path.exists():
        bridge = pd.read_csv(path)
        sums = bridge.groupby("region_key")["area_weight"].sum()
        bad = sums[(sums - 1.0).abs() > TOLERANCE]
        if len(bad):
            errors.append(
                f"Basin area weights do not sum to 1.0 for region_keys "
                f"{list(bad.index)}. Water stress would be double counted."
            )

    # Exactly one latest year.
    path = src / "dim_year.csv"
    if path.exists():
        years = pd.read_csv(path)
        n_latest = years["is_latest"].astype(str).str.lower().isin(
            ["true", "1"]).sum()
        if n_latest != 1:
            errors.append(
                f"dim_year has {n_latest} rows flagged is_latest, expected "
                "exactly 1. v_siting_inputs depends on this."
            )

    # Marginal rate should not fall below the average rate. If it does, the
    # non-baseload column is probably mismapped.
    path = src / "fact_grid_emissions.csv"
    if path.exists():
        em = pd.read_csv(path)
        if "nonbaseload_co2e_rate_lb_per_mwh" in em.columns:
            bad = em[em["nonbaseload_co2e_rate_lb_per_mwh"]
                     < em["co2e_rate_lb_per_mwh"]]
            if len(bad):
                errors.append(
                    f"{len(bad)} rows where the non-baseload rate is below the "
                    "average rate. Check the eGRID column mapping: SRC2ERTA is "
                    "the average rate, SRC2ERTB is non-baseload."
                )

    return errors


def load_table(conn: psycopg.Connection, table: str, path: Path) -> int:
    df = pd.read_csv(path)
    if df.empty:
        return 0

    cols = list(df.columns)
    collist = ", ".join(f'"{c}"' for c in cols)

    with conn.cursor() as cur:
        cur.execute(f"TRUNCATE dc.{table} CASCADE")
        with cur.copy(
            f"COPY dc.{table} ({collist}) FROM STDIN"
        ) as copy:
            for row in df.itertuples(index=False, name=None):
                copy.write_row([None if pd.isna(v) else v for v in row])
    return len(df)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--src", default=Path("data/processed"), type=Path)
    p.add_argument("--skip-checks", action="store_true",
                   help="load even if invariant checks fail (not recommended)")
    args = p.parse_args()

    load_dotenv()
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        sys.exit("DATABASE_URL is not set. Copy .env.example to .env and fill it in.")

    print("Checking invariants...")
    errors = check_invariants(args.src)
    if errors:
        for e in errors:
            print(f"  FAIL: {e}")
        if not args.skip_checks:
            sys.exit("\nAborting. Fix the ingest, or pass --skip-checks to override.")
        print("\n  Continuing anyway because --skip-checks was passed.\n")
    else:
        print("  all clear\n")

    with psycopg.connect(dsn) as conn:
        for table, filename in LOAD_ORDER:
            path = args.src / filename
            if not path.exists():
                print(f"  skip  dc.{table:24s} ({filename} not found)")
                continue
            n = load_table(conn, table, path)
            print(f"  load  dc.{table:24s} {n:7,d} rows")
        conn.commit()

    print("\nLoaded. Now run: psql \"$DATABASE_URL\" -f sql/02_views.sql")


if __name__ == "__main__":
    main()
