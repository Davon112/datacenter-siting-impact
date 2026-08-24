# DAX Measure Library

Every measure the report needs, in build order. Create them in the order below;
later measures reference earlier ones.

Put all measures in a dedicated empty table called `_Measures` so the field
list stays organized. Create it with Enter Data, one dummy column, then hide
the column.

---

## 0. Setup: what-if parameters

Create these with **Modeling > New parameter > Numeric range**. Power BI
generates the table and the `... Value` measure automatically.

| Parameter name | Min | Max | Increment | Default |
|---|---|---|---|---|
| `Facility MW` | 5 | 500 | 5 | 100 |
| `Utilization Pct` | 0.30 | 1.00 | 0.05 | 0.80 |
| `Weight Carbon` | 0 | 5 | 1 | 3 |
| `Weight Water` | 0 | 5 | 1 | 2 |
| `Weight Cost` | 0 | 5 | 1 | 2 |
| `Weight Climate` | 0 | 5 | 1 | 1 |

Set `v_dim_cooling` and `v_dim_scenario` to **no relationship** with any fact
table. They are lookup tables read by `SELECTEDVALUE`, not filters.

---

## 1. Facility load

The chain from nameplate capacity to megawatt-hours actually generated. Four
distinct numbers that are routinely conflated, which is one of the reasons
published data center impact estimates disagree so widely.

```dax
Selected MW =
SELECTEDVALUE ( 'Facility MW'[Facility MW], 100 )
```

```dax
Selected Utilization =
SELECTEDVALUE ( 'Utilization Pct'[Utilization Pct], 0.80 )
```

```dax
-- PUE reads off the cooling technology the user selected.
-- The Low / Central / High switch is handled by a calculation group (section 7),
-- so this measure returns the central case and the calc group swaps the column.
Selected PUE =
COALESCE ( SELECTEDVALUE ( v_dim_cooling[PUE Central] ), 1.60 )
```

```dax
Selected WUE L per kWh =
COALESCE ( SELECTEDVALUE ( v_dim_cooling[WUE Central L per kWh] ), 0.10 )
```

```dax
-- Energy delivered to the servers themselves, before any cooling overhead.
IT Load MWh =
[Selected MW] * 8760 * [Selected Utilization]
```

```dax
-- Everything drawn at the meter: IT load plus cooling, power conversion
-- losses, and lighting.
Facility Load MWh =
[IT Load MWh] * [Selected PUE]
```

```dax
-- What has to be GENERATED upstream to deliver that. Transmission and
-- distribution losses are real and are typically 4 to 6 percent.
-- Most public estimates skip this step entirely.
Generation Required MWh =
VAR LossPct = SELECTEDVALUE ( v_fact_grid[Grid Loss Pct], 0.05 )
RETURN
    DIVIDE ( [Facility Load MWh], 1 - LossPct )
```

```dax
Cooling Overhead MWh =
[Facility Load MWh] - [IT Load MWh]
```

```dax
Cooling Overhead Pct =
DIVIDE ( [Cooling Overhead MWh], [Facility Load MWh] )
```

---

## 2. Carbon

```dax
-- Location-based Scope 2 using the average grid mix.
-- This is the number operators report.
Annual tCO2e (Average Rate) =
SUMX (
    VALUES ( v_dim_region[RegionKey] ),
    [Generation Required MWh]
        * CALCULATE ( SELECTEDVALUE ( v_fact_grid[CO2e Rate tonnes per MWh] ) )
)
```

```dax
-- Consequential estimate using the non-baseload rate as a marginal proxy.
-- A new always-on load does not consume the average mix, it consumes whatever
-- generation gets dispatched to serve it, which skews fossil.
-- The gap between this and the measure above is the honest uncertainty band.
Annual tCO2e (Marginal Rate) =
SUMX (
    VALUES ( v_dim_region[RegionKey] ),
    [Generation Required MWh]
        * CALCULATE ( SELECTEDVALUE ( v_fact_grid[Nonbaseload CO2e Rate tonnes per MWh] ) )
)
```

```dax
Carbon Method Gap tCO2e =
[Annual tCO2e (Marginal Rate)] - [Annual tCO2e (Average Rate)]
```

```dax
Carbon Method Gap Pct =
DIVIDE ( [Carbon Method Gap tCO2e], [Annual tCO2e (Average Rate)] )
```

```dax
-- Contextual anchor. US average passenger vehicle emits roughly
-- 4.6 tCO2e per year per EPA. Replace the constant with the current
-- published figure and cite it on the assumptions page.
Equivalent Passenger Vehicles =
DIVIDE ( [Annual tCO2e (Average Rate)], 4.6 )
```

```dax
-- Same facility, sited in the cleanest available region. The difference
-- between this and the current selection is the entire argument of the report.
Annual tCO2e (Best Available Region) =
VAR BestRate =
    MINX ( ALL ( v_dim_region ), CALCULATE ( [Avg CO2e Rate tonnes per MWh] ) )
RETURN
    [Generation Required MWh] * BestRate
```

```dax
Avg CO2e Rate tonnes per MWh =
AVERAGE ( v_fact_grid[CO2e Rate tonnes per MWh] )
```

```dax
Siting Carbon Penalty tCO2e =
[Annual tCO2e (Average Rate)] - [Annual tCO2e (Best Available Region)]
```

---

## 3. Water

```dax
-- WUE is expressed per kWh of IT load, not facility load. Applying it to
-- facility load is a common and material error.
Annual Water Liters =
[IT Load MWh] * 1000 * [Selected WUE L per kWh]
```

```dax
Annual Water Gallons =
DIVIDE ( [Annual Water Liters], 3.785411784 )
```

```dax
Daily Water Gallons =
DIVIDE ( [Annual Water Gallons], 365 )
```

```dax
-- Weights consumption by how scarce water is where it is drawn.
-- 10 million gallons in a low-stress basin is not the same event as
-- 10 million gallons in an extremely-high-stress basin.
Water Stress Weighted Gallons =
[Annual Water Gallons]
    * DIVIDE ( SELECTEDVALUE ( v_fact_grid[Water Stress Score], 2.5 ), 2.5 )
```

```dax
-- Offsite water: thermoelectric generation consumes water too. A facility
-- with zero onsite water use still has a water footprint through its power.
-- Replace the placeholder factor with a cited withdrawal intensity by fuel mix.
Indirect Water Gallons (Generation) =
[Generation Required MWh] * 250    -- PLACEHOLDER gal/MWh, see ASSUMPTIONS.md
```

```dax
Total Water Gallons =
[Annual Water Gallons] + [Indirect Water Gallons (Generation)]
```

---

## 4. Cost and grid impact

```dax
Annual Energy Cost USD =
[Facility Load MWh] * 1000
    * SELECTEDVALUE ( v_fact_grid[Industrial Price USD per kWh], 0.07 )
```

```dax
Implied Cost per tCO2e Avoided =
VAR CleanestCost =
    MINX ( ALL ( v_dim_region ), CALCULATE ( [Annual Energy Cost USD] ) )
VAR CostDelta = [Annual Energy Cost USD] - CleanestCost
RETURN
    DIVIDE ( CostDelta, -[Siting Carbon Penalty tCO2e] )
```

```dax
-- The number that drives permitting fights and rate cases.
Facility Share of BA Load =
DIVIDE (
    [Facility Load MWh],
    SELECTEDVALUE ( v_fact_grid[BA Annual Demand MWh] )
)
```

```dax
Facility Share of BA Load Label =
VAR Share = [Facility Share of BA Load]
RETURN
    SWITCH (
        TRUE (),
        ISBLANK ( Share ),  "No load data",
        Share >= 0.05,      "Material: over 5% of regional load",
        Share >= 0.01,      "Notable: 1% to 5% of regional load",
        Share >= 0.002,     "Modest: under 1% of regional load",
                            "Negligible"
    )
```

---

## 5. Siting score

The composite is deliberately transparent and user-reweightable. A black-box
score would be the least defensible thing in the report.

```dax
Weight Total =
    SELECTEDVALUE ( 'Weight Carbon'[Weight Carbon], 3 )
  + SELECTEDVALUE ( 'Weight Water'[Weight Water], 2 )
  + SELECTEDVALUE ( 'Weight Cost'[Weight Cost], 2 )
  + SELECTEDVALUE ( 'Weight Climate'[Weight Climate], 1 )
```

```dax
-- Ranks arrive from SQL already normalized so higher is always better.
-- See the note in sql/02_views.sql on why that inversion lives there.
Siting Score =
VAR wC = SELECTEDVALUE ( 'Weight Carbon'[Weight Carbon], 3 )
VAR wW = SELECTEDVALUE ( 'Weight Water'[Weight Water], 2 )
VAR wP = SELECTEDVALUE ( 'Weight Cost'[Weight Cost], 2 )
VAR wK = SELECTEDVALUE ( 'Weight Climate'[Weight Climate], 1 )
VAR Total = wC + wW + wP + wK
RETURN
    DIVIDE (
          wC * AVERAGE ( v_siting_inputs[Carbon Rank] )
        + wW * AVERAGE ( v_siting_inputs[Water Rank] )
        + wP * AVERAGE ( v_siting_inputs[Cost Rank] )
        + wK * AVERAGE ( v_siting_inputs[Climate Rank] ),
        Total
    ) * 100
```

```dax
Siting Rank =
IF (
    NOT ISBLANK ( [Siting Score] ),
    RANKX ( ALL ( v_dim_region ), [Siting Score], , DESC, DENSE )
)
```

```dax
Is Top 5 Region =
IF ( [Siting Rank] <= 5, 1, 0 )
```

```dax
-- Feeds a dynamic title so the page always states its own conclusion.
Best Region Label =
VAR Best =
    TOPN ( 1, ALL ( v_dim_region ), [Siting Score], DESC )
RETURN
    "Best fit under current weights: "
        & MAXX ( Best, v_dim_region[Region Label] )
```

---

## 6. Feasibility gates

A region can score well and still be unusable for the selected workload.
Gates prevent the scorecard from recommending something physically wrong.

```dax
Required Rack Density kW =
SELECTEDVALUE ( v_dim_scenario[Typical Rack Density kW], 12 )
```

```dax
Cooling Feasible =
VAR MaxDensity = SELECTEDVALUE ( v_dim_cooling[Max Rack Density kW], 15 )
RETURN
    IF ( [Required Rack Density kW] <= MaxDensity, 1, 0 )
```

```dax
Feasibility Warning =
IF (
    [Cooling Feasible] = 0,
    "Selected cooling cannot support "
        & FORMAT ( [Required Rack Density kW], "0" )
        & " kW racks. Choose liquid or immersion.",
    BLANK ()
)
```

---

## 7. Calculation group: Low / Central / High

Build this in **Tabular Editor** (free version is fine). It is the single
highest-value technical element in the report, because it makes every number on
every page switchable between conservative and aggressive assumptions without
duplicating a single measure.

Calculation group name: `Assumption Case`

| Calculation item | Expression |
|---|---|
| `Central` | `SELECTEDMEASURE ()` |
| `Low` | see below |
| `High` | see below |

```dax
-- Calculation item: Low
CALCULATE (
    SELECTEDMEASURE (),
    'PUE Override'[Case] = "Low"
)
```

The clean way to implement the swap without a filter table is to make
`Selected PUE` and `Selected WUE L per kWh` case-aware directly:

```dax
Selected PUE =
VAR Case = SELECTEDVALUE ( 'Assumption Case'[Case], "Central" )
RETURN
    SWITCH (
        Case,
        "Low",  COALESCE ( SELECTEDVALUE ( v_dim_cooling[PUE Low] ),  1.45 ),
        "High", COALESCE ( SELECTEDVALUE ( v_dim_cooling[PUE High] ), 1.85 ),
                COALESCE ( SELECTEDVALUE ( v_dim_cooling[PUE Central] ), 1.60 )
    )
```

```dax
Selected WUE L per kWh =
VAR Case = SELECTEDVALUE ( 'Assumption Case'[Case], "Central" )
RETURN
    SWITCH (
        Case,
        "Low",  COALESCE ( SELECTEDVALUE ( v_dim_cooling[WUE Low L per kWh] ),  0.05 ),
        "High", COALESCE ( SELECTEDVALUE ( v_dim_cooling[WUE High L per kWh] ), 0.20 ),
                COALESCE ( SELECTEDVALUE ( v_dim_cooling[WUE Central L per kWh] ), 0.10 )
    )
```

If you prefer to skip Tabular Editor, add a one-column Enter Data table
`Assumption Case` with values Low, Central, High, leave it unrelated, and
expose it as a slicer. The `SWITCH` above works identically.

---

## 8. Range display

```dax
Annual tCO2e Range Label =
VAR LowCase  = CALCULATE ( [Annual tCO2e (Average Rate)],  'Assumption Case'[Case] = "Low" )
VAR HighCase = CALCULATE ( [Annual tCO2e (Marginal Rate)], 'Assumption Case'[Case] = "High" )
RETURN
    FORMAT ( LowCase, "#,##0" ) & " to " & FORMAT ( HighCase, "#,##0" ) & " tCO2e"
```

Use this as the card value on page 1 rather than a single number. A range that
spans a low-PUE average-rate estimate to a high-PUE marginal-rate estimate is
an honest representation of what is actually knowable, and it is far more
defensible in an interview than a false-precision point estimate.

---

## Naming conventions used here

- Measures are Title Case with units in the name: `Annual Water Gallons`, not `Water`.
- Units are never implicit. Any measure whose value has a unit says so.
- Placeholder constants are marked `PLACEHOLDER` in a comment and tracked in
  `docs/ASSUMPTIONS.md`. Nothing ships with an untracked magic number.
