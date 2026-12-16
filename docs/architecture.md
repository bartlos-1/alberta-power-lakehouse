# Architecture

## Data flow

1. **Extract (Azure Functions, see ADR-007).** `aeso-extract` calls the AESO API gateway
   (`https://apimgw.aeso.ca/public`, key in the `API-KEY` header) and uploads each response to a Unity
   Catalog Volume through the Databricks Files API. It runs as a Python function app on the Flex
   Consumption plan (`azure/`):
   - The `snapshot` timer runs every 15 minutes (`0 */15 * * * *`) and lands `csd_summary` (generation
     by fuel type and interchange) and `csd_assets` (per-asset generation).
   - The `daily` timer runs at 08:00 UTC and lands the last 3 days of `pool_price`, `smp` and `load`,
     plus `asset_list`.
   - Secrets are Key Vault references resolved with the app's managed identity. Runs and failures are
     logged to Application Insights.
   - GitHub Actions keeps `backfill.yml` for historical ranges, which it runs in 31-day chunks (7 days
     for SMP). The ingest workflows remain as manual fallbacks (`workflow_dispatch`).
2. **Landing.** `/Volumes/<catalog>/raw/landing/<dataset>/ingest_date=YYYY-MM-DD/<window>_<hash>.json`.
   Each file is an envelope `{dataset, params, extracted_at, payload}`. The payload is exactly what the API
   returned.
3. **Bronze** (`src/pipeline/bronze.py`). This layer has one Auto Loader streaming table per dataset. Each
   file becomes one row of raw text, with the source path and ingest time added for lineage.
4. **Silver** (`src/pipeline/silver.py`). Envelopes are parsed by `aeso_lakehouse.transforms.parsing`,
   then checked with expectations: rows with broken keys are dropped, and range violations only raise
   warnings. `AUTO CDC` then merges into one row per business key, sequenced by `extracted_at`. The asset
   list is stored as SCD Type 2.
5. **Gold** (`src/pipeline/gold/*.sql`). This layer holds the star schema, built as materialized views.
6. **Job** (`resources/jobs.yml`). It runs every 6 hours at 02:20, 08:20, 14:20 and 20:20 (Alberta time), so the 02:20 run picks up
   the daily extract before the site export. It does four things in order:
   refresh the pipeline, rebuild the analysis views, write the data quality summary from the pipeline
   event log, and apply grants.
7. **Dashboard** (`dashboards/alberta_power.lvdash.json`). The AI/BI dashboard is deployed with the
   bundle and reads the analysis views.

8. **Public site** (`site/`, `.github/workflows/pages.yml`). Once a day, GitHub Actions runs
   `aeso-export-site`, which queries the gold analysis views on the SQL warehouse and writes about 12
   small JSON files. It then publishes `site/` to GitHub Pages. Visitors load static files only: no
   login, no credentials in the browser, and no warehouse compute per visit. That matters because a
   Free Edition dashboard can't be shared with people outside the account.

## Environments

| | dev | prod |
|---|---|---|
| Schemas | `dev_<user>_bronze`, `dev_<user>_silver`, `dev_<user>_gold` | `bronze`, `silver`, `gold` |
| Resource names | prefixed `[dev <user>]` | as defined |
| Job schedule | paused (development mode) | every 6 hours |
| Deployed by | `databricks bundle deploy` from a laptop | `deploy.yml` after CI passes on `main` |

Both targets read the same landing volume. Extraction only happens once, and dev pipelines replay the
same raw files into their own schemas.

## Databricks Free Edition constraints and how the design handles them

| Constraint | Effect on this project |
|---|---|
| Outbound internet is limited to trusted domains | API calls run in Azure Functions, not in Databricks (ADR-001, ADR-007) |
| Serverless compute only | The pipeline, job notebooks and dashboard warehouse all run on serverless |
| One active pipeline per type, 5 concurrent job tasks | A single triggered pipeline and a 4-task job with `max_concurrent_runs: 1` |
| Daily compute quota | The pipeline is triggered, not continuous. An hourly job hit it on 2026-12-19 and compute stayed off for over a day; the job now runs every 6 hours (`refresh_cron`). Raw files keep landing during an outage and are picked up on the next run |
| No commercial use | This is a personal portfolio project |

## Failure handling

- **API errors.** HTTP 429 and 5xx are retried with exponential backoff, honouring `Retry-After`. If a
  dataset or chunk still fails, it is logged and the run continues. The run then exits non-zero so
  GitHub marks it red.
- **Missed snapshots.** Timer triggers fire on schedule and flag late runs (`past_due`). Any gap that
  does happen shows up in `fact_fuel_mix_hourly.snapshot_count`, and hourly averages use whichever
  snapshots exist.
- **Revised data.** The daily pull fetches the last 3 days again. A revised payload gets a new file name
  (because its hash changes), and `AUTO CDC` keeps the newest version. An identical payload overwrites
  the same file and is not processed twice.
- **Upstream schema changes.** Bronze stores raw text, so it never breaks. Silver parses every field as a
  string and then casts it. New fields are ignored and missing fields become NULL, which the
  expectations then catch.
- **Scheduled workflows.** GitHub disables cron workflows after 60 days without repository activity. The
  daily landing activity does not count as activity, so push a commit or re-enable the workflows when
  that happens.
