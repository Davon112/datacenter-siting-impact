"""
make_sample_data.py

Generates a structurally complete, schema-conformant sample dataset so the
Power BI model, relationships, DAX and page layout can all be built and tested
before any real download finishes.

IMPORTANT
    Every number this script produces is a PLACEHOLDER. The magnitudes are set
    to be plausible so that visuals do not look broken, but they are NOT
    citable and must not appear in the published report. The real ingest
    scripts in src/ingest/ overwrite these files with sourced data, and
    docs/ASSUMPTIONS.md tracks which is which.

    The column names, grains, keys and data types match sql/01_schema.sql
    exactly. That is the whole point: swapping placeholder for real data must
    require zero changes in Power BI.

Usage
    python src/model/make_sample_data.py --out data/processed --seed 42
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from pathlib import Path
import random


YEARS = list(range(2018, 2025))
LATEST_YEAR = max(YEARS)


# ---------------------------------------------------------------------------
# Reference skeleton
#
# eGRID subregions paired with a representative state and rough 2023-era
# carbon intensity in lb CO2e per MWh. These anchor values keep the synthetic
# spread realistic (a clean hydro region really is several times cleaner than
# a coal-heavy one) without pretending to be precise.
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class RegionSeed:
    subregion_code: str
    subregion_name: str
    state_code: str
    state_name: str
    ba_code: str
    ba_name: str
    lat: float
    lon: float
    co2e_anchor: float          # lb CO2e per MWh, average mix
    price_anchor: float         # cents per kWh, industrial
    cdd_anchor: float           # cooling degree days, base 65F
    water_stress_anchor: float  # Aqueduct 0-5 scale
    dc_market: str | None


REGION_SEEDS: list[RegionSeed] = [
    RegionSeed("SRVC", "SERC Virginia/Carolina", "VA", "Virginia",
               "PJM", "PJM Interconnection", 37.43, -78.66,
               610.0, 7.2, 1450, 2.1, "Northern Virginia"),
    RegionSeed("RFCE", "RFC East", "OH", "Ohio",
               "PJM", "PJM Interconnection", 40.42, -82.91,
               720.0, 6.9, 1000, 1.4, "Central Ohio"),
    RegionSeed("ERCT", "ERCOT All", "TX", "Texas",
               "ERCO", "Electric Reliability Council of Texas", 31.10, -97.65,
               800.0, 5.9, 2900, 3.2, "Dallas-Fort Worth"),
    RegionSeed("AZNM", "WECC Southwest", "AZ", "Arizona",
               "AZPS", "Arizona Public Service", 34.05, -111.09,
               760.0, 6.6, 3900, 4.4, "Phoenix"),
    RegionSeed("NWPP", "WECC Northwest", "OR", "Oregon",
               "BPAT", "Bonneville Power Administration", 43.80, -120.55,
               590.0, 6.1, 500, 1.7, "Hillsboro"),
    RegionSeed("NWPP", "WECC Northwest", "WA", "Washington",
               "BPAT", "Bonneville Power Administration", 47.40, -120.47,
               300.0, 5.2, 350, 1.2, "Quincy"),
    RegionSeed("CAMX", "WECC California", "CA", "California",
               "CISO", "California ISO", 36.78, -119.42,
               520.0, 15.8, 1600, 4.1, "Santa Clara"),
    RegionSeed("MROW", "MRO West", "IA", "Iowa",
               "MISO", "Midcontinent ISO", 42.01, -93.21,
               680.0, 6.3, 1050, 1.3, "Des Moines"),
    RegionSeed("MROW", "MRO West", "NE", "Nebraska",
               "SWPP", "Southwest Power Pool", 41.49, -99.90,
               900.0, 6.0, 1200, 2.6, None),
    RegionSeed("SPSO", "SPP South", "KS", "Kansas",
               "SWPP", "Southwest Power Pool", 38.50, -98.38,
               780.0, 7.1, 1500, 2.9, None),
    RegionSeed("SRMV", "SERC Mississippi Valley", "MO", "Missouri",
               "MISO", "Midcontinent ISO", 38.57, -92.60,
               1150.0, 6.8, 1450, 1.6, None),
    RegionSeed("NEWE", "NPCC New England", "MA", "Massachusetts",
               "ISNE", "ISO New England", 42.41, -71.38,
               530.0, 14.9, 800, 1.9, None),
    RegionSeed("NYUP", "NPCC Upstate NY", "NY", "New York",
               "NYIS", "New York ISO", 43.00, -75.50,
               230.0, 6.5, 650, 1.1, None),
    RegionSeed("RMPA", "WECC Rockies", "UT", "Utah",
               "PACE", "PacifiCorp East", 39.32, -111.09,
               1290.0, 6.4, 1200, 4.6, None),
    RegionSeed("SRSO", "SERC South", "GA", "Georgia",
               "SOCO", "Southern Company", 32.16, -82.90,
               780.0, 6.2, 2100, 1.5, "Atlanta"),
]


FUELS = [
    # code,     name,             category,     carbon_free, dispatchable, order, color
    ("COAL",    "Coal",           "Fossil",     False, True,  1, "#4A4A4A"),
    ("NG",      "Natural Gas",    "Fossil",     False, True,  2, "#8C6D3F"),
    ("OIL",     "Oil",            "Fossil",     False, True,  3, "#6B4423"),
    ("NUCLEAR", "Nuclear",        "Nuclear",    True,  True,  4, "#7B5EA7"),
    ("HYDRO",   "Hydro",          "Renewable",  True,  True,  5, "#2E7D9A"),
    ("WIND",    "Wind",           "Renewable",  True,  False, 6, "#4FA3A5"),
    ("SOLAR",   "Solar",          "Renewable",  True,  False, 7, "#D4A24C"),
    ("BIOMASS", "Biomass",        "Renewable",  False, True,  8, "#7A8B4F"),
    ("GEO",     "Geothermal",     "Renewable",  True,  True,  9, "#A0522D"),
    ("OTHF",    "Other / Unknown","Other",      False, False, 10, "#9E9E9E"),
]


# PUE and WUE ranges below are directionally consistent with published
# operator disclosures and cooling literature. Replace with cited figures
# before publishing; docs/ASSUMPTIONS.md is where each one gets its source.
COOLING_TECHS = [
    # code, name, pue lo/ctr/hi, wue lo/ctr/hi (L per kWh IT), max rack kW, capex idx
    ("AIR_CRAC",   "Conventional air (CRAC/CRAH)",
     1.45, 1.60, 1.85, 0.05, 0.10, 0.20, 15.0, 1.00,
     "Lowest capex, highest power overhead. Effectively no onsite water beyond humidification. "
     "Cannot support high-density AI racks."),
    ("AIR_ECON",   "Air-side economization",
     1.20, 1.30, 1.45, 0.05, 0.15, 0.30, 20.0, 1.15,
     "Uses outside air when conditions allow. Strongly climate dependent, which is why "
     "cooling degree days and wet bulb are in the model."),
    ("EVAP",       "Evaporative / adiabatic",
     1.12, 1.20, 1.35, 1.20, 1.80, 2.60, 30.0, 1.25,
     "Best-in-class PUE in dry climates, but the water cost is the highest in the set and "
     "dry climates are exactly where water stress is highest. This is the central tension "
     "of the whole report."),
    ("DTC_LIQUID", "Direct-to-chip liquid",
     1.08, 1.15, 1.25, 0.10, 0.30, 0.70, 80.0, 1.60,
     "Sharply reduces onsite water versus evaporative while supporting AI rack densities. "
     "Higher capex and retrofit complexity."),
    ("IMMERSION",  "Single-phase immersion",
     1.03, 1.08, 1.15, 0.02, 0.08, 0.20, 120.0, 1.95,
     "Lowest PUE and lowest water, highest capex and most operationally novel. "
     "Limited hardware compatibility."),
]


SCENARIOS = [
    (1, "AI training campus, 250 MW",   "AI_TRAINING",  250.0, 0.90, "DTC_LIQUID", 80.0,
     "Large GPU training cluster. High, steady draw and high rack density. Power availability, "
     "not land or fiber, is the binding constraint.", True),
    (2, "AI inference cluster, 60 MW",  "AI_INFERENCE",  60.0, 0.75, "DTC_LIQUID", 45.0,
     "Serving workload. Lower utilization than training and more latency sensitive, "
     "which constrains siting toward population centers.", False),
    (3, "Hyperscale cloud, 100 MW",     "ENTERPRISE",   100.0, 0.65, "EVAP", 12.0,
     "Conventional mixed cloud workload at hyperscale.", False),
    (4, "Colocation facility, 30 MW",   "COLO",          30.0, 0.55, "AIR_ECON", 8.0,
     "Multi-tenant colo. Lower utilization because tenants provision for peak.", False),
]


def jitter(rng: random.Random, value: float, pct: float) -> float:
    """Apply symmetric proportional noise."""
    return value * (1.0 + rng.uniform(-pct, pct))


def year_trend(year: int, annual_change: float) -> float:
    """Compound a yearly rate of change relative to the latest year."""
    return (1.0 + annual_change) ** (year - LATEST_YEAR)


def write_csv(path: Path, header: list[str], rows: list[list]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(rows)
    print(f"  wrote {path.name:32s} {len(rows):6,d} rows")


def build(out_dir: Path, seed: int) -> None:
    rng = random.Random(seed)
    out = Path(out_dir)

    print(f"Generating placeholder dataset into {out}/")

    # -- dim_year ----------------------------------------------------------
    write_csv(
        out / "dim_year.csv",
        ["year_key", "calendar_year", "is_latest", "egrid_edition"],
        [[y, y, y == LATEST_YEAR, f"eGRID{y}"] for y in YEARS],
    )

    # -- dim_fuel ----------------------------------------------------------
    write_csv(
        out / "dim_fuel.csv",
        ["fuel_key", "fuel_code", "fuel_name", "fuel_category",
         "is_carbon_free", "is_dispatchable", "display_order", "display_hex_color"],
        [[i + 1, *f] for i, f in enumerate(FUELS)],
    )
    fuel_key_by_code = {f[0]: i + 1 for i, f in enumerate(FUELS)}

    # -- dim_cooling_tech --------------------------------------------------
    write_csv(
        out / "dim_cooling_tech.csv",
        ["cooling_key", "cooling_code", "cooling_name",
         "pue_low", "pue_central", "pue_high",
         "wue_low_l_per_kwh", "wue_central_l_per_kwh", "wue_high_l_per_kwh",
         "max_rack_density_kw", "relative_capex_index", "notes", "source_note"],
        [[i + 1, *c, "PLACEHOLDER - replace with cited value"]
         for i, c in enumerate(COOLING_TECHS)],
    )
    cooling_key_by_code = {c[0]: i + 1 for i, c in enumerate(COOLING_TECHS)}

    # -- dim_scenario ------------------------------------------------------
    write_csv(
        out / "dim_scenario.csv",
        ["scenario_key", "scenario_name", "scenario_type", "it_capacity_mw",
         "avg_utilization_pct", "default_cooling_key", "typical_rack_density_kw",
         "description", "is_default"],
        [[k, name, stype, mw, util, cooling_key_by_code[cool], dens, desc, dflt]
         for (k, name, stype, mw, util, cool, dens, desc, dflt) in SCENARIOS],
    )

    # -- dim_region --------------------------------------------------------
    region_rows = []
    for i, r in enumerate(REGION_SEEDS, start=1):
        region_rows.append([
            i, r.subregion_code, r.subregion_name, r.state_code, r.state_name,
            r.subregion_code[:4], r.ba_code, r.ba_name,
            r.lat, r.lon,
            r.dc_market is not None, r.dc_market or "",
            "PLACEHOLDER - replace from eGRID plant file + EIA-860",
        ])
    write_csv(
        out / "dim_region.csv",
        ["region_key", "egrid_subregion_code", "egrid_subregion_name",
         "state_code", "state_name", "nerc_region_code",
         "balancing_authority_code", "balancing_authority_name",
         "centroid_latitude", "centroid_longitude",
         "is_major_dc_market", "dc_market_label", "source_note"],
        region_rows,
    )

    # -- dim_water_basin + bridge -----------------------------------------
    basin_rows, bridge_rows = [], []
    stress_bands = [
        (0.0, "Low"), (1.0, "Low-Medium"), (2.0, "Medium-High"),
        (3.0, "High"), (4.0, "Extremely High"),
    ]
    for i, r in enumerate(REGION_SEEDS, start=1):
        # Give each region two basins so the bridge exercises the many-to-many
        # logic the real Aqueduct join will need.
        for j, weight in enumerate([0.7, 0.3], start=0):
            basin_key = (i - 1) * 2 + j + 1
            score = max(0.0, min(5.0, jitter(rng, r.water_stress_anchor, 0.15)))
            band = next(label for threshold, label in reversed(stress_bands)
                        if score >= threshold)
            basin_rows.append([
                basin_key, f"AQ-{basin_key:04d}",
                f"{r.state_name} basin {j + 1}",
                round(score / 5.0 * 1.2, 3), band, round(score, 1),
                "PLACEHOLDER - replace from WRI Aqueduct 4.0",
            ])
            bridge_rows.append([i, basin_key, weight])

    write_csv(
        out / "dim_water_basin.csv",
        ["basin_key", "aqueduct_basin_id", "basin_name",
         "baseline_water_stress", "stress_category", "stress_score_0_5", "source_note"],
        basin_rows,
    )
    write_csv(
        out / "bridge_region_basin.csv",
        ["region_key", "basin_key", "area_weight"],
        bridge_rows,
    )

    # -- fact_grid_emissions ----------------------------------------------
    # The grid has been decarbonizing, so older years get a higher rate.
    emissions_rows = []
    for i, r in enumerate(REGION_SEEDS, start=1):
        for y in YEARS:
            trend = year_trend(y, -0.030)          # ~3% cleaner per year
            co2e = jitter(rng, r.co2e_anchor * trend, 0.04)
            emissions_rows.append([
                i, y,
                round(co2e, 3),
                round(co2e * 0.995, 3),            # CO2 alone, slightly below CO2e
                round(jitter(rng, 22.0, 0.2), 3),  # CH4 lb/GWh
                round(jitter(rng, 8.0, 0.2), 3),   # N2O lb/GWh
                round(jitter(rng, co2e * 0.00060, 0.3), 4),
                round(jitter(rng, co2e * 0.00090, 0.5), 4),
                # Non-baseload rate runs above the average rate because marginal
                # generation skews toward dispatchable fossil units.
                round(co2e * rng.uniform(1.10, 1.45), 3),
                round(jitter(rng, 180_000_000, 0.35), 2),
                round(rng.uniform(0.043, 0.062), 4),
                "PLACEHOLDER",
            ])
    write_csv(
        out / "fact_grid_emissions.csv",
        ["region_key", "year_key", "co2e_rate_lb_per_mwh", "co2_rate_lb_per_mwh",
         "ch4_rate_lb_per_gwh", "n2o_rate_lb_per_gwh",
         "nox_rate_lb_per_mwh", "so2_rate_lb_per_mwh",
         "nonbaseload_co2e_rate_lb_per_mwh", "net_generation_mwh",
         "grid_gross_loss_pct", "source_file"],
        emissions_rows,
    )

    # -- fact_resource_mix -------------------------------------------------
    # Shape the mix so that dirtier regions lean coal and cleaner ones lean
    # hydro, nuclear and wind. Shares are normalized to sum to exactly 1.
    mix_rows = []
    for i, r in enumerate(REGION_SEEDS, start=1):
        dirtiness = min(1.0, max(0.0, (r.co2e_anchor - 200.0) / 1200.0))
        for y in YEARS:
            renewable_growth = 1.0 + 0.06 * (y - min(YEARS))
            weights = {
                "COAL":    dirtiness ** 2 * 0.55,
                "NG":      0.20 + dirtiness * 0.25,
                "OIL":     0.005,
                "NUCLEAR": (1.0 - dirtiness) * 0.28,
                "HYDRO":   (1.0 - dirtiness) * 0.22,
                "WIND":    (1.0 - dirtiness * 0.4) * 0.16 * renewable_growth,
                "SOLAR":   (1.0 - dirtiness * 0.5) * 0.07 * renewable_growth,
                "BIOMASS": 0.012,
                "GEO":     0.006,
                "OTHF":    0.010,
            }
            weights = {k: max(0.0, jitter(rng, v, 0.18)) for k, v in weights.items()}
            total = sum(weights.values())
            region_gen = 180_000_000.0
            for code, w in weights.items():
                pct = w / total
                mix_rows.append([
                    i, y, fuel_key_by_code[code],
                    round(region_gen * pct, 2), round(pct, 6), "PLACEHOLDER",
                ])
    write_csv(
        out / "fact_resource_mix.csv",
        ["region_key", "year_key", "fuel_key",
         "generation_mwh", "generation_pct", "source_file"],
        mix_rows,
    )

    # -- fact_electricity_price -------------------------------------------
    price_rows = []
    for i, r in enumerate(REGION_SEEDS, start=1):
        for y in YEARS:
            trend = year_trend(y, 0.035)           # prices drifting up
            industrial = jitter(rng, r.price_anchor * trend, 0.05)
            price_rows.append([i, y, "INDUSTRIAL", round(industrial, 4), "PLACEHOLDER"])
            price_rows.append([i, y, "COMMERCIAL",
                               round(industrial * rng.uniform(1.35, 1.60), 4), "PLACEHOLDER"])
    write_csv(
        out / "fact_electricity_price.csv",
        ["region_key", "year_key", "sector", "price_cents_per_kwh", "source_file"],
        price_rows,
    )

    # -- fact_climate ------------------------------------------------------
    climate_rows = []
    for i, r in enumerate(REGION_SEEDS, start=1):
        for y in YEARS:
            cdd = jitter(rng, r.cdd_anchor * year_trend(y, 0.012), 0.08)
            hdd = jitter(rng, max(200.0, 7000.0 - r.cdd_anchor * 1.4), 0.10)
            wet_bulb = 45.0 + (cdd / 4000.0) * 25.0
            free_hours = max(0.0, 8760.0 - cdd * 1.7)
            climate_rows.append([
                i, y, round(cdd, 1), round(hdd, 1),
                round(jitter(rng, wet_bulb, 0.05), 2),
                round(free_hours, 1), "PLACEHOLDER",
            ])
    write_csv(
        out / "fact_climate.csv",
        ["region_key", "year_key", "cooling_degree_days_65f", "heating_degree_days_65f",
         "mean_wet_bulb_f", "free_cooling_hours_est", "source_file"],
        climate_rows,
    )

    # -- fact_grid_load ----------------------------------------------------
    ba_seen: dict[str, float] = {}
    for r in REGION_SEEDS:
        ba_seen.setdefault(r.ba_code, rng.uniform(60_000_000, 420_000_000))
    load_rows = []
    for ba_code, anchor in ba_seen.items():
        for y in YEARS:
            demand = jitter(rng, anchor * year_trend(y, 0.018), 0.03)
            load_rows.append([
                ba_code, y, round(demand, 2),
                round(demand / 8760.0 * rng.uniform(1.5, 1.9), 2), "PLACEHOLDER",
            ])
    write_csv(
        out / "fact_grid_load.csv",
        ["balancing_authority_code", "year_key",
         "annual_demand_mwh", "peak_demand_mw", "source_file"],
        load_rows,
    )

    print("\nDone. Every value above is a placeholder pending real ingest.")
    print("Next: load these into Postgres, run sql/01_schema.sql then sql/02_views.sql,")
    print("then point Power BI at the dc.v_* views.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="data/processed",
                        help="output directory for CSVs")
    parser.add_argument("--seed", type=int, default=42,
                        help="random seed for reproducibility")
    args = parser.parse_args()
    build(Path(args.out), args.seed)


if __name__ == "__main__":
    main()
