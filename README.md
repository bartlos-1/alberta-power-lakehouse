# Alberta Power Lakehouse

A medallion lakehouse on **Databricks** for the Alberta electricity market. Data comes from the
public API of the AESO (Alberta Electric System Operator). It covers hourly pool price, system
marginal price, load and forecast, and generation by fuel type and by individual asset. The
project lands the data incrementally, validates it, models it as a star schema with SCD Type 2
history, and serves it in an AI/BI dashboard. Everything is defined as code and deployed with
Databricks Asset Bundles and GitHub Actions.

**Live dashboard: https://bartlos-1.github.io/alberta-power-lakehouse/** (refreshed daily from the gold layer)

> **Status:** the extractor has been verified against the live AESO API, and real responses are
> kept as contract-test fixtures.

## Architecture

```mermaid
flowchart LR
    A[AESO public API<br/>apimgw.aeso.ca] -->|Azure Functions timers<br/>every 15 min + daily| B[(UC Volume<br/>raw/landing<br/>JSON envelopes)]
    B -->|Auto Loader| C[Bronze<br/>raw text, append-only]
    C -->|parse + expectations<br/>AUTO CDC| D[Silver<br/>typed, deduplicated,<br/>SCD2 asset history]
    D -->|materialized views| E[Gold<br/>star schema]
    E --> F[Analysis views]
    F --> G[AI/BI dashboard]
    F -->|daily export<br/>GitHub Actions| P[Public dashboard<br/>GitHub Pages]
    C -. event log .-> H[DQ summary]
    H --> G
```

| Layer | What it holds | Key technique |
|---|---|---|
| Landing | One JSON envelope per API call (`dataset/ingest_date=…/window_hash.json`) | Idempotent file names (window + payload hash) |
| Bronze | Raw file text plus lineage (`_source_file`, `_ingested_at`) | Auto Loader, schema-change proof |
| Silver | One row per business key, latest revision wins | Expectations (drop/warn), `AUTO CDC` upserts, **SCD Type 2** for assets |
| Gold | `dim_datetime`, `dim_asset`, `dim_fuel_type`, `fact_pool_price_hourly`, `fact_load_hourly`, `fact_fuel_mix_hourly`, `fact_generation_snapshot` | Star schema, point-in-time SCD2 join, DST-safe UTC keys |
| Analysis | Price spikes, fuel mix by price band, load forecast accuracy, renewables trend, price duration curve, hourly profile | Window functions, gaps-and-islands, percentiles, rolling averages |

The details are in [docs/architecture.md](docs/architecture.md),
[docs/data_model.md](docs/data_model.md) and [docs/decisions.md](docs/decisions.md).

## Questions the gold layer answers

- **What does power cost by hour and by season?** The data shows the on-peak vs off-peak spread
  and the evening peak (`v_hourly_price_profile`).
- **How often does Alberta spike, and for how long?** Runs of consecutive hours at or above the
  P99 price are grouped into episodes (`v_price_spikes`, using gaps-and-islands).
- **What is running when prices are high?** Each fuel's share of generation in the top 5% of
  price hours is compared with all other hours (`v_fuel_mix_by_price_band`).
- **How good is the AESO load forecast?** MAPE, bias and RMSE by hour ending and season
  (`v_load_forecast_accuracy`).
- **How fast is renewable share growing?** Daily wind, solar and hydro share with 7- and 30-day
  rolling averages (`v_renewables_trend`).

## Repository layout

```
databricks.yml              bundle: variables, dev/prod targets
resources/                  schemas, pipeline, job, dashboard (YAML)
src/aeso_lakehouse/extract  API client, dataset registry, landing writer, CLI (runs in Azure Functions)
azure/                      Bicep infrastructure, function app (timer triggers), package + deploy script
src/aeso_lakehouse/transforms  pure PySpark parsers shared by the pipeline and the tests
src/pipeline/               Lakeflow Declarative Pipeline: bronze.py, silver.py, gold/*.sql
src/sql/analysis/           analysis views (rebuilt by the job after each refresh)
src/sql/setup/              grants and schema comments
src/jobs/                   job notebooks: SQL runner, data quality summary
dashboards/                 AI/BI dashboard definition (inside Databricks)
src/aeso_lakehouse/export   daily export of gold aggregates to JSON for the public site
site/                       public static dashboard (Observable Plot), deployed to GitHub Pages
tests/                      extractor unit tests, parser tests and gold SQL tests on local Spark
.github/workflows/          CI, Databricks deploy, manual backfill and ingest fallback, Pages site
```

## Running it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"          # needs Java 11+ for the local Spark tests
pytest                           # 54 tests: extractor, parsers, live-API contract, gold SQL, site export, Azure function
aeso-extract --local-dir ./landing snapshot   # try the extractor without Databricks
```

To deploy end to end (Free Edition workspace, landing volume, backfill and schedule), follow
[docs/setup.md](docs/setup.md).

## Testing

- **Extractor:** mocked HTTP calls check the auth header, date chunking, retries on 5xx,
  error handling, landing paths and idempotent file names.
- **Parsers:** run on a local SparkSession against fixtures. They cover the day daylight saving
  ends (two UTC hours that are both 01:00 in Alberta), unsettled prices left blank, negative
  storage output, and malformed files.
- **Live contract:** trimmed real AESO responses must parse with no NULL keys and no duplicate
  keys, and every fuel code in them must be mapped in `dim_fuel_type`.
- **Gold SQL:** the actual `.sql` files from `src/pipeline/gold` and `src/sql/analysis` run on
  local Spark against emulated silver tables. The tests check that a later price revision
  replaces the earlier one, the time-weighted SMP average, that fuel shares sum to 1, the 23- and
  25-hour days at the DST changes, that the SCD2 join picks the right asset version without
  fan-out, and spike episode detection.

## Tech

Databricks (Lakeflow Declarative Pipelines, Auto Loader, Unity Catalog, AI/BI dashboards,
Asset Bundles, serverless), Azure (Functions on Flex Consumption, Key Vault, Application Insights,
Bicep, managed identity), PySpark, Spark SQL, Python (requests, databricks-sdk), pytest, GitHub Actions.
