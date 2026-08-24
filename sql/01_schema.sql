-- =============================================================================
-- Data Center Siting & Environmental Impact
-- 01_schema.sql : dimensional model (star schema)
--
-- Dialect: PostgreSQL 14+
-- SQL Server notes are inline where the syntax differs.
--
-- Design intent
--   The facility itself is NOT stored. Facility size, utilization, PUE and
--   cooling technology are what-if parameters supplied in Power BI at report
--   time. This database stores only the observed / published characteristics
--   of PLACES. That keeps the model small, keeps every stored row traceable to
--   a public source, and lets the report answer "what if" without a reload.
-- =============================================================================

DROP SCHEMA IF EXISTS dc CASCADE;
CREATE SCHEMA dc;

-- SQL Server:
--   IF SCHEMA_ID('dc') IS NULL EXEC('CREATE SCHEMA dc');

SET search_path TO dc;


-- =============================================================================
-- DIMENSIONS
-- =============================================================================

-- -----------------------------------------------------------------------------
-- dim_region
--   Grain: one row per eGRID subregion per state intersection.
--
--   Why this grain: emissions rates are published by eGRID subregion, but
--   electricity price and most siting conversation happens at state level, and
--   several states span multiple subregions (Texas, New York, Virginia).
--   Modeling the intersection avoids a many-to-many bridge later.
-- -----------------------------------------------------------------------------
CREATE TABLE dim_region (
    region_key              INTEGER      PRIMARY KEY,
    egrid_subregion_code    VARCHAR(10)  NOT NULL,   -- e.g. SRVC, RFCE, ERCT
    egrid_subregion_name    VARCHAR(120) NOT NULL,
    state_code              CHAR(2)      NOT NULL,
    state_name              VARCHAR(60)  NOT NULL,
    nerc_region_code        VARCHAR(10),
    balancing_authority_code VARCHAR(20),
    balancing_authority_name VARCHAR(120),
    centroid_latitude       NUMERIC(9,6),            -- for the map visual
    centroid_longitude      NUMERIC(9,6),
    is_major_dc_market      BOOLEAN      NOT NULL DEFAULT FALSE,
    dc_market_label         VARCHAR(60),             -- 'Northern Virginia', 'Central Ohio'
    source_note             VARCHAR(200)
);

COMMENT ON TABLE dim_region IS
  'Place dimension. One row per eGRID subregion x state. Sourced from EPA eGRID plant file and EIA-860.';

-- SQL Server: BOOLEAN -> BIT, NUMERIC -> DECIMAL, COMMENT ON -> sp_addextendedproperty.


-- -----------------------------------------------------------------------------
-- dim_year
--   Deliberately a year dimension, not a date dimension. Every published
--   source in this model is annual. A full date table would imply a daily
--   grain the data does not have, which is a common portfolio mistake.
-- -----------------------------------------------------------------------------
CREATE TABLE dim_year (
    year_key        INTEGER PRIMARY KEY,   -- 2018 .. 2024
    calendar_year   INTEGER NOT NULL,
    is_latest       BOOLEAN NOT NULL DEFAULT FALSE,
    egrid_edition   VARCHAR(20)            -- 'eGRID2023'
);


-- -----------------------------------------------------------------------------
-- dim_fuel
--   Resource mix categories, normalized across eGRID and EIA naming.
-- -----------------------------------------------------------------------------
CREATE TABLE dim_fuel (
    fuel_key            INTEGER      PRIMARY KEY,
    fuel_code           VARCHAR(20)  NOT NULL,   -- COAL, NG, NUCLEAR, WIND, SOLAR, HYDRO, OTHF
    fuel_name           VARCHAR(60)  NOT NULL,
    fuel_category       VARCHAR(30)  NOT NULL,   -- Fossil / Nuclear / Renewable / Other
    is_carbon_free      BOOLEAN      NOT NULL,
    is_dispatchable     BOOLEAN      NOT NULL,   -- matters for 24/7 matching claims
    display_order       INTEGER      NOT NULL,
    display_hex_color   CHAR(7)                  -- keeps chart colors consistent across pages
);


-- -----------------------------------------------------------------------------
-- dim_cooling_tech
--   The single biggest lever a designer controls, and the clearest tradeoff in
--   the whole report: liquid cooling cuts water sharply but shifts the burden
--   back onto power draw and capital cost.
--
--   PUE and WUE are stored as low/central/high so every downstream number can
--   be presented as a range. This is the honesty mechanism for the report.
-- -----------------------------------------------------------------------------
CREATE TABLE dim_cooling_tech (
    cooling_key             INTEGER      PRIMARY KEY,
    cooling_code            VARCHAR(30)  NOT NULL,  -- AIR_CRAC, AIR_ECON, EVAP, DTC_LIQUID, IMMERSION
    cooling_name            VARCHAR(80)  NOT NULL,
    pue_low                 NUMERIC(4,3) NOT NULL,
    pue_central             NUMERIC(4,3) NOT NULL,
    pue_high                NUMERIC(4,3) NOT NULL,
    wue_low_l_per_kwh       NUMERIC(6,3) NOT NULL,  -- liters of onsite water per kWh of IT load
    wue_central_l_per_kwh   NUMERIC(6,3) NOT NULL,
    wue_high_l_per_kwh      NUMERIC(6,3) NOT NULL,
    max_rack_density_kw     NUMERIC(6,1),           -- feasibility gate for AI workloads
    relative_capex_index    NUMERIC(4,2),           -- 1.00 = conventional air baseline
    notes                   VARCHAR(400),
    source_note             VARCHAR(200)
);


-- -----------------------------------------------------------------------------
-- dim_water_basin
--   WRI Aqueduct baseline water stress, joined to regions by dominant basin.
-- -----------------------------------------------------------------------------
CREATE TABLE dim_water_basin (
    basin_key               INTEGER      PRIMARY KEY,
    aqueduct_basin_id       VARCHAR(30),
    basin_name              VARCHAR(120),
    baseline_water_stress   NUMERIC(6,3),           -- Aqueduct raw ratio
    stress_category         VARCHAR(30),            -- Low / Low-Medium / Medium-High / High / Extremely High
    stress_score_0_5        NUMERIC(3,1),           -- Aqueduct normalized score
    source_note             VARCHAR(200)
);


-- -----------------------------------------------------------------------------
-- dim_scenario
--   Named, savable facility archetypes. The what-if parameters let a reader
--   dial anything they want; these give the report a set of defensible
--   starting points to compare, so page 1 is not a blank slate.
-- -----------------------------------------------------------------------------
CREATE TABLE dim_scenario (
    scenario_key            INTEGER      PRIMARY KEY,
    scenario_name           VARCHAR(80)  NOT NULL,  -- 'AI training campus, 250 MW'
    scenario_type           VARCHAR(40)  NOT NULL,  -- AI_TRAINING / AI_INFERENCE / ENTERPRISE / COLO
    it_capacity_mw          NUMERIC(8,2) NOT NULL,
    avg_utilization_pct     NUMERIC(5,4) NOT NULL,  -- 0.0000 to 1.0000
    default_cooling_key     INTEGER      REFERENCES dim_cooling_tech(cooling_key),
    typical_rack_density_kw NUMERIC(6,1),
    description             VARCHAR(400),
    is_default              BOOLEAN      NOT NULL DEFAULT FALSE
);


-- =============================================================================
-- FACTS
-- =============================================================================

-- -----------------------------------------------------------------------------
-- fact_grid_emissions
--   Grain: one row per region per year.
--   Source: EPA eGRID subregion output emission rate file.
--
--   Both the total output rate and the non-baseload rate are stored. The
--   distinction drives page 3: a new always-on 24/7 load does not consume the
--   average grid mix, it consumes whatever is on the margin. Reporting only
--   the average rate is the most common way these analyses understate impact.
-- -----------------------------------------------------------------------------
CREATE TABLE fact_grid_emissions (
    region_key              INTEGER NOT NULL REFERENCES dim_region(region_key),
    year_key                INTEGER NOT NULL REFERENCES dim_year(year_key),
    co2e_rate_lb_per_mwh    NUMERIC(10,3) NOT NULL,
    co2_rate_lb_per_mwh     NUMERIC(10,3),
    ch4_rate_lb_per_gwh     NUMERIC(10,3),
    n2o_rate_lb_per_gwh     NUMERIC(10,3),
    nox_rate_lb_per_mwh     NUMERIC(10,4),
    so2_rate_lb_per_mwh     NUMERIC(10,4),
    nonbaseload_co2e_rate_lb_per_mwh NUMERIC(10,3),
    net_generation_mwh      NUMERIC(16,2),
    grid_gross_loss_pct     NUMERIC(6,4),   -- transmission losses, applied on top of site load
    source_file             VARCHAR(120),
    PRIMARY KEY (region_key, year_key)
);


-- -----------------------------------------------------------------------------
-- fact_resource_mix
--   Grain: one row per region per year per fuel.
-- -----------------------------------------------------------------------------
CREATE TABLE fact_resource_mix (
    region_key          INTEGER NOT NULL REFERENCES dim_region(region_key),
    year_key            INTEGER NOT NULL REFERENCES dim_year(year_key),
    fuel_key            INTEGER NOT NULL REFERENCES dim_fuel(fuel_key),
    generation_mwh      NUMERIC(16,2) NOT NULL,
    generation_pct      NUMERIC(7,6)  NOT NULL,
    source_file         VARCHAR(120),
    PRIMARY KEY (region_key, year_key, fuel_key)
);


-- -----------------------------------------------------------------------------
-- fact_electricity_price
--   Grain: one row per state per year per sector.
--   Source: EIA Electric Power Monthly / Form 861. Industrial is the right
--   sector for a large facility, but commercial is stored for comparison.
-- -----------------------------------------------------------------------------
CREATE TABLE fact_electricity_price (
    region_key              INTEGER NOT NULL REFERENCES dim_region(region_key),
    year_key                INTEGER NOT NULL REFERENCES dim_year(year_key),
    sector                  VARCHAR(20) NOT NULL,   -- INDUSTRIAL / COMMERCIAL
    price_cents_per_kwh     NUMERIC(8,4) NOT NULL,
    source_file             VARCHAR(120),
    PRIMARY KEY (region_key, year_key, sector)
);


-- -----------------------------------------------------------------------------
-- fact_climate
--   Grain: one row per region per year.
--   Source: NOAA nCLIMDIV / station normals.
--   Cooling degree days drive how many hours free cooling is available, which
--   is the physical reason the same building has a different PUE in Phoenix
--   than in Minneapolis.
-- -----------------------------------------------------------------------------
CREATE TABLE fact_climate (
    region_key                  INTEGER NOT NULL REFERENCES dim_region(region_key),
    year_key                    INTEGER NOT NULL REFERENCES dim_year(year_key),
    cooling_degree_days_65f     NUMERIC(9,1),
    heating_degree_days_65f     NUMERIC(9,1),
    mean_wet_bulb_f             NUMERIC(6,2),   -- the number evaporative cooling actually cares about
    free_cooling_hours_est      NUMERIC(9,1),
    source_file                 VARCHAR(120),
    PRIMARY KEY (region_key, year_key)
);


-- -----------------------------------------------------------------------------
-- fact_grid_load
--   Grain: one row per balancing authority per year.
--   Drives the "this facility equals X percent of local load" number, which is
--   what actually drives permitting and rate-case fights.
-- -----------------------------------------------------------------------------
CREATE TABLE fact_grid_load (
    balancing_authority_code    VARCHAR(20) NOT NULL,
    year_key                    INTEGER NOT NULL REFERENCES dim_year(year_key),
    annual_demand_mwh           NUMERIC(16,2) NOT NULL,
    peak_demand_mw              NUMERIC(12,2),
    source_file                 VARCHAR(120),
    PRIMARY KEY (balancing_authority_code, year_key)
);


-- -----------------------------------------------------------------------------
-- bridge_region_basin
--   A region can overlap several basins. Weight sums to 1.0 per region so a
--   weighted-average water stress score can be computed without double counting.
-- -----------------------------------------------------------------------------
CREATE TABLE bridge_region_basin (
    region_key      INTEGER NOT NULL REFERENCES dim_region(region_key),
    basin_key       INTEGER NOT NULL REFERENCES dim_water_basin(basin_key),
    area_weight     NUMERIC(6,5) NOT NULL,
    PRIMARY KEY (region_key, basin_key)
);


-- =============================================================================
-- INDEXES
-- =============================================================================
CREATE INDEX ix_grid_emissions_year   ON fact_grid_emissions (year_key);
CREATE INDEX ix_resource_mix_year     ON fact_resource_mix (year_key, fuel_key);
CREATE INDEX ix_price_year            ON fact_electricity_price (year_key, sector);
CREATE INDEX ix_region_subregion      ON dim_region (egrid_subregion_code);
CREATE INDEX ix_region_state          ON dim_region (state_code);
