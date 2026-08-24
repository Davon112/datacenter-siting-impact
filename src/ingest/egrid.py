"""
egrid.py

Parses the EPA eGRID annual workbook into the CSVs that load into
dc.fact_grid_emissions and dc.fact_resource_mix.

Run this locally. It expects the eGRID workbook already downloaded into
data/raw/ rather than fetching it, because EPA changes the URL structure
between editions and a hardcoded download link is a maintenance trap.

    1. Go to the EPA eGRID data page and download the latest full workbook
       (an .xlsx, roughly 20 MB).
    2. Drop it in data/raw/
    3. python src/ingest/egrid.py --workbook data/raw/eGRID2023_data.xlsx --year 2023

Sheet naming
    eGRID sheet names carry a two-digit year suffix that changes every edition:
    SRL23 in eGRID2023, SRL22 in eGRID2022. The --year argument drives the
    suffix so the script survives an edition bump without edits.

    Relevant sheets:
        SRL{yy}  subregion level, emission rates and resource mix
        ST{yy}   state level
        PLNT{yy} plant level, used to attribute plants to balancing authorities

Column names
    EPA also renames columns between editions. Everything referenced here goes
    through COLUMN_MAP so a rename is a one-line fix in one place instead of a
    hunt through the parsing logic.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import pandas as pd


# Second header row in eGRID sheets holds the machine-readable names.
HEADER_ROW = 1

# Map our field names to eGRID column names. Suffix {yy} is substituted.
COLUMN_MAP = {
    "subregion_code":       "SUBRGN",
    "subregion_name":       "SRNAME",
    "co2e_rate_lb_per_mwh": "SRC2ERTA",   # total output emission rate, CO2e
    "co2_rate_lb_per_mwh":  "SRCO2RTA",
    "ch4_rate_lb_per_gwh":  "SRCH4RTA",
    "n2o_rate_lb_per_gwh":  "SRN2ORTA",
    "nox_rate_lb_per_mwh":  "SRNOXRTA",
    "so2_rate_lb_per_mwh":  "SRSO2RTA",
    "nonbaseload_co2e_rate_lb_per_mwh": "SRC2ERTB",  # non-baseload output rate
    "net_generation_mwh":   "SRNGENAN",
    "grid_gross_loss_pct":  "SRGGL",
}

# Resource mix percentage columns, eGRID naming, mapped to our fuel codes.
RESOURCE_MIX_MAP = {
    "COAL":    "SRCLPR",
    "OIL":     "SROLPR",
    "NG":      "SRGSPR",
    "NUCLEAR": "SRNCPR",
    "HYDRO":   "SRHYPR",
    "BIOMASS": "SRBMPR",
    "WIND":    "SRWIPR",
    "SOLAR":   "SRSOPR",
    "GEO":     "SRGTPR",
    "OTHF":    "SROFPR",
}


def load_sheet(workbook: Path, sheet: str) -> pd.DataFrame:
    try:
        df = pd.read_excel(workbook, sheet_name=sheet, header=HEADER_ROW)
    except ValueError:
        available = pd.ExcelFile(workbook).sheet_names
        sys.exit(
            f"Sheet '{sheet}' not found in {workbook.name}.\n"
            f"Available sheets: {', '.join(available)}\n"
            "Check the --year argument matches the workbook edition."
        )
    df.columns = [str(c).strip() for c in df.columns]
    return df


def require_columns(df: pd.DataFrame, columns: list[str], sheet: str) -> None:
    missing = [c for c in columns if c not in df.columns]
    if missing:
        sys.exit(
            f"Columns missing from sheet {sheet}: {', '.join(missing)}\n"
            "EPA renames columns between editions. Update COLUMN_MAP at the top "
            "of this file rather than patching the parsing logic below."
        )


def build_emissions(df: pd.DataFrame, region_lookup: dict[str, list[int]],
                    year: int, source_file: str) -> pd.DataFrame:
    require_columns(df, list(COLUMN_MAP.values()), "subregion")

    slim = df[list(COLUMN_MAP.values())].copy()
    slim.columns = list(COLUMN_MAP.keys())
    slim = slim.dropna(subset=["subregion_code"])

    rows = []
    unmatched = set()
    for _, r in slim.iterrows():
        code = str(r["subregion_code"]).strip()
        region_keys = region_lookup.get(code)
        if not region_keys:
            unmatched.add(code)
            continue
        # A subregion maps to several region_keys because dim_region is at
        # subregion x state grain. The emission rate is identical for each.
        for rk in region_keys:
            rows.append({
                "region_key": rk,
                "year_key": year,
                "co2e_rate_lb_per_mwh": r["co2e_rate_lb_per_mwh"],
                "co2_rate_lb_per_mwh": r["co2_rate_lb_per_mwh"],
                "ch4_rate_lb_per_gwh": r["ch4_rate_lb_per_gwh"],
                "n2o_rate_lb_per_gwh": r["n2o_rate_lb_per_gwh"],
                "nox_rate_lb_per_mwh": r["nox_rate_lb_per_mwh"],
                "so2_rate_lb_per_mwh": r["so2_rate_lb_per_mwh"],
                "nonbaseload_co2e_rate_lb_per_mwh":
                    r["nonbaseload_co2e_rate_lb_per_mwh"],
                "net_generation_mwh": r["net_generation_mwh"],
                # eGRID publishes gross loss as a percent, model stores a ratio.
                "grid_gross_loss_pct": pd.to_numeric(
                    r["grid_gross_loss_pct"], errors="coerce") / 100.0,
                "source_file": source_file,
            })

    if unmatched:
        print(f"  WARNING: {len(unmatched)} subregions in eGRID not present in "
              f"dim_region and skipped: {', '.join(sorted(unmatched))}")

    return pd.DataFrame(rows)


def build_resource_mix(df: pd.DataFrame, region_lookup: dict[str, list[int]],
                       fuel_lookup: dict[str, int], year: int,
                       source_file: str) -> pd.DataFrame:
    cols = ["SUBRGN", "SRNGENAN"] + list(RESOURCE_MIX_MAP.values())
    require_columns(df, cols, "subregion")

    rows = []
    for _, r in df.dropna(subset=["SUBRGN"]).iterrows():
        code = str(r["SUBRGN"]).strip()
        region_keys = region_lookup.get(code)
        if not region_keys:
            continue
        total_gen = pd.to_numeric(r["SRNGENAN"], errors="coerce")

        shares = {}
        for fuel_code, col in RESOURCE_MIX_MAP.items():
            pct = pd.to_numeric(r[col], errors="coerce")
            shares[fuel_code] = 0.0 if pd.isna(pct) else float(pct) / 100.0

        # eGRID percentages do not always sum to exactly 100 due to rounding.
        # Renormalize so the model's invariant holds, and report the drift so a
        # genuine parsing error is not silently absorbed by the fix.
        total_share = sum(shares.values())
        if total_share <= 0:
            continue
        if abs(total_share - 1.0) > 0.02:
            print(f"  WARNING: {code} resource mix sums to {total_share:.4f}, "
                  "check column mapping")
        shares = {k: v / total_share for k, v in shares.items()}

        for rk in region_keys:
            for fuel_code, share in shares.items():
                rows.append({
                    "region_key": rk,
                    "year_key": year,
                    "fuel_key": fuel_lookup[fuel_code],
                    "generation_mwh": (total_gen or 0) * share,
                    "generation_pct": round(share, 6),
                    "source_file": source_file,
                })

    return pd.DataFrame(rows)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workbook", required=True, type=Path,
                   help="path to the downloaded eGRID .xlsx")
    p.add_argument("--year", required=True, type=int,
                   help="eGRID data year, e.g. 2023")
    p.add_argument("--processed", default=Path("data/processed"), type=Path,
                   help="directory holding dim_region.csv and dim_fuel.csv")
    args = p.parse_args()

    if not args.workbook.exists():
        sys.exit(f"Workbook not found: {args.workbook}")

    yy = f"{args.year % 100:02d}"
    sheet = f"SRL{yy}"
    print(f"Reading {args.workbook.name}, sheet {sheet}")

    regions = pd.read_csv(args.processed / "dim_region.csv")
    fuels = pd.read_csv(args.processed / "dim_fuel.csv")

    region_lookup: dict[str, list[int]] = {}
    for _, r in regions.iterrows():
        region_lookup.setdefault(
            str(r["egrid_subregion_code"]).strip(), []
        ).append(int(r["region_key"]))
    fuel_lookup = {str(r["fuel_code"]): int(r["fuel_key"])
                   for _, r in fuels.iterrows()}

    df = load_sheet(args.workbook, sheet)

    emissions = build_emissions(df, region_lookup, args.year, args.workbook.name)
    mix = build_resource_mix(df, region_lookup, fuel_lookup,
                             args.year, args.workbook.name)

    out_e = args.processed / f"fact_grid_emissions_{args.year}.csv"
    out_m = args.processed / f"fact_resource_mix_{args.year}.csv"
    emissions.to_csv(out_e, index=False)
    mix.to_csv(out_m, index=False)

    print(f"  wrote {out_e.name:38s} {len(emissions):6,d} rows")
    print(f"  wrote {out_m.name:38s} {len(mix):6,d} rows")
    print("\nUpdate docs/ASSUMPTIONS.md: G-01, G-03 and G-04 move from "
          "PLACEHOLDER to CITED. Record the eGRID edition and today's date.")


if __name__ == "__main__":
    main()
