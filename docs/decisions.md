# Design decisions

## ADR-001: Extract in GitHub Actions and land files in a UC Volume

**Context.** Databricks Free Edition only allows outbound internet access to a set of trusted domains,
so a pipeline or job cannot call `apimgw.aeso.ca`.

**Decision.** A small Python CLI (`aeso-extract`) runs on GitHub-hosted runners on a cron schedule. It
writes raw responses to a Unity Catalog Volume through the Databricks Files API, and the lakehouse picks
them up with Auto Loader.

**Consequences.** Extraction and processing are separate: each can fail and be re-run on its own, and the
landing zone is a replayable record of everything the API returned. The trade-off is that GitHub cron is
best-effort, so 15-minute snapshots can arrive late or be skipped (see ADR-002). The same pattern is
common in production, with an external extractor or integration tool landing raw files in object
storage.

## ADR-002: Build our own history for snapshot-only data

**Context.** Generation by fuel type and by asset is only available as a "current" snapshot. No API
returns its history.

**Decision.** Poll every 15 minutes, keep every snapshot in silver (keyed by `effective_at_utc`), and
average the snapshots per hour in gold.

**Consequences.** Fuel-mix history only starts when the project goes live, while prices and load can be
backfilled to 2020. An hour with missed snapshots is averaged from fewer points, and
`snapshot_count` makes that visible.

## ADR-003: Bronze stores raw text, silver parses with explicit schemas

**Decision.** Auto Loader reads each file as a single text value (`wholetext`). Parsing uses explicit
schemas in `aeso_lakehouse.transforms.parsing`, which read every field as a string and then cast it.

**Why.** AESO mixes JSON numbers and numeric strings, and uses blank strings for "not available yet".
Schema inference would guess types differently from file to file. With this design, bronze never fails
on an upstream change, and all typing logic sits in one module that is unit-tested locally.

## ADR-004: AUTO CDC instead of hand-written MERGE

**Decision.** Silver tables use the pipeline's `AUTO CDC` flow, keyed on the business key and sequenced
by `extracted_at`.

**Why.** Daily pulls overlap by 3 days on purpose, and AESO revises recent hours. `AUTO CDC` handles
out-of-order arrival, picks the latest version deterministically, and gives SCD Type 2 for the asset
list with one argument. A hand-written `MERGE` would need the same logic re-implemented, plus its own
checkpointing.

## ADR-005: Gold in SQL, transforms in Python

**Decision.** Parsing is written in Python (PySpark functions). Gold models and analysis views are
written in SQL files.

**Why.** Parsing nested JSON is easier to test in Python. Dimensional models read best as SQL, which
also makes them reviewable by analysts. The SQL is still tested: `tests/test_sql_models.py` runs the
actual files on local Spark.

## ADR-006: Databricks Free Edition (and the path to Azure)

**Decision.** Run on Free Edition, which costs nothing and doesn't expire, so the pipeline can keep
collecting data for months.

**Path to Azure Databricks.** Nothing in the bundle is specific to Free Edition. On Azure you would:

1. Add an `azure` target to `databricks.yml`, with the workspace host and a dedicated catalog.
2. Create an ADLS Gen2 account and register it as a Unity Catalog external location. Then point the
   landing volume at it (an external volume) so raw files live in the company's own storage.
3. Move secrets to Azure Key Vault, either through a Key Vault-backed secret scope or through GitHub
   OIDC federation to a service principal (which removes the need for a long-lived PAT).
4. Optionally, run extraction in Azure Data Factory or Azure Functions instead of GitHub Actions. The
   landing contract (envelope format and paths) stays the same.
