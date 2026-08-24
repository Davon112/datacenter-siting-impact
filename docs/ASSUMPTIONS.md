# Assumptions Register

Every constant, conversion factor and modeling choice in this project, with its
current source status. Page 6 of the report renders a version of this table.

**Status values**

| Status | Meaning |
|---|---|
| `CITED` | Traced to a named public source with a retrieval date |
| `DERIVED` | Computed from cited inputs, method documented below |
| `PLACEHOLDER` | Invented for scaffolding. Must not appear in the published report |

Rule for this project: **no number reaches a published visual while still
marked PLACEHOLDER.** The report is allowed to say "we do not know", it is not
allowed to imply precision it does not have.

---

## 1. Physical constants and conversions

| ID | Constant | Value | Status | Source |
|---|---|---|---|---|
| C-01 | Hours per year | 8,760 | `CITED` | Definitional. Leap years ignored, effect is 0.27% |
| C-02 | Pounds per metric ton | 2,204.622622 | `CITED` | Definitional |
| C-03 | Liters per US gallon | 3.785411784 | `CITED` | Definitional |
| C-04 | kWh per MWh | 1,000 | `CITED` | Definitional |

## 2. Grid and emissions

| ID | Assumption | Status | Notes |
|---|---|---|---|
| G-01 | CO2e rate by eGRID subregion | `PLACEHOLDER` | Replace from eGRID subregion output emission rate file. Record eGRID edition and retrieval date here. |
| G-02 | Non-baseload rate used as marginal proxy | `DERIVED` | eGRID's non-baseload rate approximates the mix serving incremental load. It is **not** a true marginal rate. A real one requires hourly dispatch data from CAMPD. This limitation is stated on page 3 and in the README. |
| G-03 | Grid gross loss percentage | `PLACEHOLDER` | eGRID publishes this by subregion. Currently synthetic in the 4.3% to 6.2% band. |
| G-04 | Resource mix shares | `PLACEHOLDER` | Replace from eGRID resource mix file. Shares must sum to exactly 1.000 per region-year; the loader asserts this. |
| G-05 | Balancing authority annual demand | `PLACEHOLDER` | Replace from EIA-861 or EIA Hourly Electric Grid Monitor annual rollup. |

## 3. Facility model

| ID | Assumption | Status | Notes |
|---|---|---|---|
| F-01 | PUE by cooling technology (low/central/high) | `PLACEHOLDER` | Directionally consistent with operator disclosures and cooling literature, but not yet traced. Needs a named citation per technology. |
| F-02 | WUE by cooling technology, L per kWh **of IT load** | `PLACEHOLDER` | Same. Note the denominator: applying WUE to facility load rather than IT load is a common and material error, roughly a 20% to 60% overstatement depending on PUE. |
| F-03 | Max rack density by cooling technology | `PLACEHOLDER` | Used only as a feasibility gate, not in any quantitative output. Lower precision requirement. |
| F-04 | Utilization is constant year-round | `DERIVED` | Simplifying assumption. Real training clusters run near-flat, colo does not. Seasonality is out of scope at annual grain. |
| F-05 | PUE is constant year-round | `DERIVED` | False in reality, and most false exactly where it matters. Phoenix in August and Phoenix in February are different facilities. Flagged as a limitation. |
| F-06 | Relative capex index | `PLACEHOLDER` | Illustrative only. Not used in any published calculation in v1. |

## 4. Water

| ID | Assumption | Status | Notes |
|---|---|---|---|
| W-01 | Baseline water stress by basin | `PLACEHOLDER` | Replace from WRI Aqueduct 4.0. Record version and indicator used. |
| W-02 | Region-to-basin area weights | `PLACEHOLDER` | Currently a flat 0.7 / 0.3 split. Real version needs GIS area intersection. Weights must sum to 1.0 per region; the loader asserts this. |
| W-03 | Indirect water in generation, 250 gal/MWh | `PLACEHOLDER` | Single flat factor is a real weakness. Thermoelectric withdrawal intensity varies by an order of magnitude across fuels, so this should become fuel-mix weighted using USGS data. Tracked as a v3 item. |
| W-04 | Water stress weighting divisor of 2.5 | `DERIVED` | Midpoint of the Aqueduct 0 to 5 scale, so a mid-stress basin weights to 1.0x. An arbitrary but disclosed normalization choice. |

## 5. Climate

| ID | Assumption | Status | Notes |
|---|---|---|---|
| K-01 | Cooling degree days, base 65F | `PLACEHOLDER` | Replace from NOAA nCLIMDIV. Base 65F is the US convention but is not the right threshold for a data center; noted as a limitation. |
| K-02 | Mean wet bulb temperature | `PLACEHOLDER` | The physically correct metric for evaporative cooling feasibility. Currently derived from CDD via a linear fit, which is a placeholder relationship, not a real one. |
| K-03 | Free cooling hours estimate | `PLACEHOLDER` | Currently `8760 - CDD * 1.7`, an invented relationship. Replace with hours below a stated dry-bulb or wet-bulb threshold from hourly TMY data. |

## 6. Context and equivalence figures

| ID | Assumption | Status | Notes |
|---|---|---|---|
| X-01 | Passenger vehicle equivalent, 4.6 tCO2e/yr | `PLACEHOLDER` | EPA publishes this figure and updates it. Cite the current version with a retrieval date. |
| X-02 | Sector-level growth figures (IEA, Gartner, EIA AEO) | `CITED` | Used for narrative framing on page 1 only. **Never used as an input to a calculation.** Published estimates for the same year differ materially across these sources, and where they do, the report shows the spread rather than picking one. |

## 7. Explicitly out of scope for v1

Absence here is a choice, not an oversight. Each is listed on page 6 of the report.

- Embodied carbon of construction, servers, and accelerators. For AI hardware
  on short refresh cycles this is not a rounding error.
- Scope 3 emissions of any kind.
- Backup generator testing and runtime emissions.
- Renewable PPAs, RECs, and 24/7 hourly carbon-free matching. These change
  reported figures substantially and are the main reason operator-reported
  numbers diverge from location-based estimates.
- Transmission infrastructure buildout required to serve new load.
- Land use, noise, and local air quality.
- Grid reliability and capacity adequacy effects.

## 8. Change log

| Date | ID | Change |
|---|---|---|
| [YYYY-MM-DD] | all | Initial scaffold, all facility and grid values placeholder |
