# Data Center Siting and Environmental Impact

A Power BI report and the SQL model behind it, answering one question:

> Given a proposed data center of a given size, workload type and cooling
> technology, where in the United States should it be built, and what does that
> choice cost in carbon, water, and dollars?

This is deliberately not a "data centers are bad" dashboard. It is a decision
tool. The interesting finding is not that data centers use power, it is that
the same facility, built in two different places, can differ by a factor of
five in annual emissions while differing by very little in operating cost.

---

## Why this is built the way it is

**The hardest problem here is not modeling, it is honesty.** There is no
public, facility-level dataset of data center energy and water consumption.
Operators do not report it. Every headline figure in circulation is a modeled
estimate, and the published estimates disagree with each other by wide margins.

Three design decisions follow from that:

1. **The database stores only places, never facilities.** Every stored row
   traces to a published government source. The facility is supplied at report
   time as a what-if parameter. Nothing about a hypothetical building is
   persisted as if it were an observation.

2. **Every output is a range, not a point.** PUE and WUE are stored as
   low / central / high. A calculation group swaps the whole report between
   cases. The headline card shows a span, not a number.

3. **Both the average-rate and marginal-rate carbon methods are shown, and
   the gap between them is itself a visual.** Reporting only the average grid
   mix is the most common way these analyses understate impact, and the report
   says so on the page rather than in a footnote.

## Architecture

```
  Public sources          Python ingest        PostgreSQL            Power BI
  ─────────────────       ─────────────        ──────────────        ──────────
  EPA eGRID          ─┐                        dc.dim_*
  EPA CAMPD API       │                        dc.fact_*        ─┐
  EIA 860 / 923 / 861 ├──▶  src/ingest/  ──▶   dc.bridge_*       ├──▶  dc.v_*  ──▶  .pbix
  NOAA nCLIMDIV       │       *.py                                │      (views
  WRI Aqueduct 4.0   ─┘                        sql/01_schema.sql ─┘       only)
```

Power BI connects to **views only**, never base tables. Restructuring a table
does not break the report, column naming is normalized once instead of in
forty places in Power Query, and the join logic stays reviewable as SQL in
version control instead of buried in M code inside a binary file.

## Repository layout

```
sql/01_schema.sql            Star schema DDL, heavily commented
sql/02_views.sql             The reporting layer Power BI imports
src/ingest/                  One script per public source
src/model/make_sample_data.py Placeholder generator, see below
powerbi/DAX_MEASURES.md      Every measure, in build order
docs/ASSUMPTIONS.md          Register of every constant and its source status
data/raw/                    Downloaded source files, gitignored
data/processed/              Load-ready CSVs, gitignored
```

## Getting started

You do not have to wait for downloads to start building the report.

```bash
git clone <repo-url> && cd datacenter-siting-impact
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Generate a schema-conformant placeholder dataset
python src/model/make_sample_data.py --out data/processed --seed 42
```

Then create the database, load, and connect:

```bash
psql "$DATABASE_URL" -f sql/01_schema.sql
python src/model/load_to_postgres.py --src data/processed
psql "$DATABASE_URL" -f sql/02_views.sql
```

In Power BI Desktop: **Get Data > PostgreSQL**, import the six `dc.v_*` views,
then work through `powerbi/DAX_MEASURES.md` top to bottom.

The placeholder data matches the real schema exactly in column names, grains,
keys and types. Swapping in real data requires zero changes on the Power BI
side. Every placeholder value is flagged `PLACEHOLDER` in its `source_file` or
`source_note` column, so a single query tells you how much of the model is
still synthetic:

```sql
SELECT COUNT(*) FROM dc.fact_grid_emissions WHERE source_file = 'PLACEHOLDER';
```

## Data sources

| Source | Provides | Notes |
|---|---|---|
| EPA eGRID | CO2e, NOx, SO2 rates and resource mix by subregion | Annual Excel workbook. EPA publishes its build scripts, useful for methodology notes. |
| EPA CAMPD API | Hourly unit-level emissions | Optional. Enables true marginal emissions instead of the non-baseload proxy. |
| EIA Forms 860 / 923 | Generation and capacity by plant | Used to attribute plants to balancing authorities. |
| EIA Electric Power Monthly | Retail price by state and sector | Industrial sector is the right one for a large facility. |
| NOAA nCLIMDIV | Cooling degree days, wet bulb | Drives free-cooling hours and therefore realistic PUE by location. |
| WRI Aqueduct 4.0 | Baseline water stress by basin | Joined through a bridge table because regions span basins. |
| IEA, Gartner, EIA AEO | Sector-level growth context | Framing only. Never used as an input to a calculation. |

## Report pages

1. **The ask.** Facility parameters, workload archetype, cooling technology.
   Headline range for carbon, water, cost. Feasibility warning if the selected
   cooling cannot support the selected rack density.
2. **Siting scorecard.** Ranked map with user-adjustable weights across carbon,
   water, cost and climate. Dynamic title that states the current winner.
3. **Carbon.** Average versus marginal rate, the gap between them, resource mix
   of the selected region, and the penalty versus the cleanest available site.
4. **Water.** Onsite consumption by cooling technology against basin stress,
   plus indirect water embedded in generation. Shows the central tension:
   evaporative cooling has the best PUE in dry climates, and dry climates are
   exactly where water is scarcest.
5. **Grid impact.** The facility as a share of local balancing authority load,
   which is the number that actually drives permitting and rate cases.
6. **Assumptions and sources.** Every constant, every conversion factor, every
   citation, and an explicit statement of what the model does not capture:
   embodied carbon of construction and hardware, Scope 3, backup generator
   runtime, and any renewable PPA or REC accounting.

## Known limitations

Stated up front because a reviewer will find them anyway, and having them
listed is worth more than having them absent.

- **Non-baseload rate is a proxy for marginal, not a true marginal rate.**
  A real marginal analysis needs hourly dispatch. The CAMPD ingest path exists
  for that and is not yet wired in.
- **Annual grain hides everything seasonal.** A facility in Phoenix has a very
  different August than February, and an annual average conceals it.
- **Operational emissions only.** No embodied carbon in construction, servers,
  or GPUs, which for short-lived AI hardware is not a small omission.
- **No renewable procurement modeling.** PPAs, RECs and 24/7 hourly matching
  materially change reported figures and are out of scope for v1.
- **Regions, not sites.** Subregion averages are a poor proxy for a specific
  interconnection point with a specific generation stack behind it.

## Roadmap

- [ ] v1: placeholder data, full model, all six pages, published
- [ ] v2: real eGRID, EIA and NOAA ingest replacing all placeholders
- [ ] v3: Aqueduct water stress joined through the basin bridge
- [ ] v4: CAMPD hourly marginal emissions
- [ ] v5: embodied carbon of hardware, amortized over refresh cycle

## License

Code MIT. Source datasets are US federal public domain or covered by their own
terms, noted per source in `docs/ASSUMPTIONS.md`.
