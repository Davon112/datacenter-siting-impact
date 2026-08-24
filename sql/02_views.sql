-- =============================================================================
-- Data Center Siting & Environmental Impact
-- 02_views.sql : the reporting layer Power BI connects to
--
-- Power BI never touches the base tables. It imports these views only.
-- Reasons this matters, and worth saying out loud in an interview:
--   1. Renaming or restructuring a base table does not break the report.
--   2. Column naming and casing is normalized here, once, not in 40 places
--      in Power Query.
--   3. The join and filter logic is reviewable in version control as SQL,
--      rather than buried in M code inside a binary .pbix.
-- =============================================================================

SET search_path TO dc;


-- -----------------------------------------------------------------------------
-- v_dim_region
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_dim_region AS
SELECT
    r.region_key                                        AS "RegionKey",
    r.egrid_subregion_code                              AS "Subregion Code",
    r.egrid_subregion_name                              AS "Subregion",
    r.state_code                                        AS "State Code",
    r.state_name                                        AS "State",
    r.nerc_region_code                                  AS "NERC Region",
    r.balancing_authority_code                          AS "BA Code",
    r.balancing_authority_name                          AS "Balancing Authority",
    r.centroid_latitude                                 AS "Latitude",
    r.centroid_longitude                                AS "Longitude",
    r.is_major_dc_market                                AS "Is Major DC Market",
    COALESCE(r.dc_market_label, 'Other')                AS "DC Market",
    r.state_name || ' (' || r.egrid_subregion_code || ')' AS "Region Label"
FROM dim_region r;


-- -----------------------------------------------------------------------------
-- v_fact_grid
--   One wide fact per region-year. Emissions, price, climate and load are all
--   at the region-year grain, so they collapse into a single fact table rather
--   than four. Fewer relationships, faster model, easier to reason about.
--
--   Note the unit conversion done here rather than in DAX: lb/MWh to
--   metric tons per MWh. Do conversions once, at the boundary.
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_fact_grid AS
SELECT
    e.region_key                                        AS "RegionKey",
    e.year_key                                          AS "YearKey",

    -- Emissions intensity, average grid mix
    e.co2e_rate_lb_per_mwh                              AS "CO2e Rate lb per MWh",
    e.co2e_rate_lb_per_mwh / 2204.622622                AS "CO2e Rate tonnes per MWh",

    -- Emissions intensity, non-baseload (marginal proxy)
    e.nonbaseload_co2e_rate_lb_per_mwh                  AS "Nonbaseload CO2e Rate lb per MWh",
    e.nonbaseload_co2e_rate_lb_per_mwh / 2204.622622    AS "Nonbaseload CO2e Rate tonnes per MWh",

    e.nox_rate_lb_per_mwh                               AS "NOx Rate lb per MWh",
    e.so2_rate_lb_per_mwh                               AS "SO2 Rate lb per MWh",

    -- Transmission losses. A facility drawing X at the meter causes
    -- X / (1 - loss) to be generated upstream.
    COALESCE(e.grid_gross_loss_pct, 0)                  AS "Grid Loss Pct",
    e.net_generation_mwh                                AS "Region Net Generation MWh",

    p.price_cents_per_kwh                               AS "Industrial Price cents per kWh",
    p.price_cents_per_kwh / 100.0                       AS "Industrial Price USD per kWh",

    c.cooling_degree_days_65f                           AS "Cooling Degree Days",
    c.mean_wet_bulb_f                                   AS "Mean Wet Bulb F",
    c.free_cooling_hours_est                            AS "Free Cooling Hours",

    l.annual_demand_mwh                                 AS "BA Annual Demand MWh",
    l.peak_demand_mw                                    AS "BA Peak Demand MW",

    ws."Weighted Water Stress"                          AS "Water Stress Score",
    ws."Water Stress Category"                          AS "Water Stress Category"

FROM fact_grid_emissions e
JOIN dim_region r
  ON r.region_key = e.region_key

LEFT JOIN fact_electricity_price p
  ON  p.region_key = e.region_key
  AND p.year_key   = e.year_key
  AND p.sector     = 'INDUSTRIAL'

LEFT JOIN fact_climate c
  ON  c.region_key = e.region_key
  AND c.year_key   = e.year_key

LEFT JOIN fact_grid_load l
  ON  l.balancing_authority_code = r.balancing_authority_code
  AND l.year_key = e.year_key

-- Collapse the region-to-basin many-to-many into one weighted score per region
-- so the star stays clean. The bridge table is preserved in the base schema for
-- anyone who wants to audit the weighting.
LEFT JOIN (
    SELECT
        b.region_key,
        SUM(w.stress_score_0_5 * b.area_weight)         AS "Weighted Water Stress",
        MAX(w.stress_category)                          AS "Water Stress Category"
    FROM bridge_region_basin b
    JOIN dim_water_basin w ON w.basin_key = b.basin_key
    GROUP BY b.region_key
) ws
  ON ws.region_key = e.region_key;


-- -----------------------------------------------------------------------------
-- v_fact_resource_mix
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_fact_resource_mix AS
SELECT
    m.region_key            AS "RegionKey",
    m.year_key              AS "YearKey",
    m.fuel_key              AS "FuelKey",
    m.generation_mwh        AS "Generation MWh",
    m.generation_pct        AS "Generation Pct"
FROM fact_resource_mix m;


-- -----------------------------------------------------------------------------
-- v_dim_fuel
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_dim_fuel AS
SELECT
    f.fuel_key              AS "FuelKey",
    f.fuel_code             AS "Fuel Code",
    f.fuel_name             AS "Fuel",
    f.fuel_category         AS "Fuel Category",
    f.is_carbon_free        AS "Is Carbon Free",
    f.is_dispatchable       AS "Is Dispatchable",
    f.display_order         AS "Fuel Sort",
    f.display_hex_color     AS "Fuel Color"
FROM dim_fuel f;


-- -----------------------------------------------------------------------------
-- v_dim_year
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_dim_year AS
SELECT
    y.year_key              AS "YearKey",
    y.calendar_year         AS "Year",
    y.is_latest             AS "Is Latest Year",
    y.egrid_edition         AS "eGRID Edition"
FROM dim_year y;


-- -----------------------------------------------------------------------------
-- v_dim_cooling
--   Exposed as a disconnected-style dimension in Power BI. The user picks a
--   cooling technology; DAX reads the selected PUE and WUE off this table via
--   SELECTEDVALUE. It is a lookup, not a filter on any fact.
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_dim_cooling AS
SELECT
    c.cooling_key                   AS "CoolingKey",
    c.cooling_code                  AS "Cooling Code",
    c.cooling_name                  AS "Cooling Technology",
    c.pue_low                       AS "PUE Low",
    c.pue_central                   AS "PUE Central",
    c.pue_high                      AS "PUE High",
    c.wue_low_l_per_kwh             AS "WUE Low L per kWh",
    c.wue_central_l_per_kwh         AS "WUE Central L per kWh",
    c.wue_high_l_per_kwh            AS "WUE High L per kWh",
    c.max_rack_density_kw           AS "Max Rack Density kW",
    c.relative_capex_index          AS "Relative Capex Index",
    c.notes                         AS "Notes"
FROM dim_cooling_tech c;


-- -----------------------------------------------------------------------------
-- v_dim_scenario
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_dim_scenario AS
SELECT
    s.scenario_key                  AS "ScenarioKey",
    s.scenario_name                 AS "Scenario",
    s.scenario_type                 AS "Scenario Type",
    s.it_capacity_mw                AS "IT Capacity MW",
    s.avg_utilization_pct           AS "Avg Utilization",
    s.default_cooling_key           AS "Default CoolingKey",
    s.typical_rack_density_kw       AS "Typical Rack Density kW",
    s.description                   AS "Description",
    s.is_default                    AS "Is Default"
FROM dim_scenario s;


-- -----------------------------------------------------------------------------
-- v_siting_inputs
--   A flat, one-row-per-region convenience view over the latest year only.
--   Feeds the ranked scorecard on page 2 without forcing the reader to pick a
--   year first. Percentile ranks are computed here because window functions
--   are cheap in SQL and awkward in DAX.
--
--   Rank direction is normalized so that in every case, HIGHER IS BETTER.
--   Getting this backwards on one metric silently corrupts the composite
--   score, so it is done once here rather than per-measure in DAX.
-- -----------------------------------------------------------------------------
CREATE OR REPLACE VIEW v_siting_inputs AS
WITH latest AS (
    SELECT year_key FROM dim_year WHERE is_latest = TRUE
),
base AS (
    SELECT
        g."RegionKey"                       AS region_key,
        g."CO2e Rate tonnes per MWh"        AS co2e_rate,
        g."Water Stress Score"              AS water_stress,
        g."Industrial Price USD per kWh"    AS price,
        g."Cooling Degree Days"             AS cdd,
        g."BA Annual Demand MWh"            AS ba_demand
    FROM v_fact_grid g
    JOIN latest y ON y.year_key = g."YearKey"
)
SELECT
    b.region_key                                                    AS "RegionKey",

    b.co2e_rate                                                     AS "CO2e Rate tonnes per MWh",
    b.water_stress                                                  AS "Water Stress Score",
    b.price                                                         AS "Price USD per kWh",
    b.cdd                                                           AS "Cooling Degree Days",
    b.ba_demand                                                     AS "BA Annual Demand MWh",

    -- Percentile ranks, 0 to 1, higher is better in all four cases.
    -- Carbon, water stress, price and cooling load are all "less is better"
    -- inputs, so each is inverted here.
    1.0 - PERCENT_RANK() OVER (ORDER BY b.co2e_rate)                AS "Carbon Rank",
    1.0 - PERCENT_RANK() OVER (ORDER BY b.water_stress)             AS "Water Rank",
    1.0 - PERCENT_RANK() OVER (ORDER BY b.price)                    AS "Cost Rank",
    1.0 - PERCENT_RANK() OVER (ORDER BY b.cdd)                      AS "Climate Rank",

    -- Grid headroom is "more is better" and is NOT inverted.
    PERCENT_RANK() OVER (ORDER BY b.ba_demand)                      AS "Grid Headroom Rank"

FROM base b;
