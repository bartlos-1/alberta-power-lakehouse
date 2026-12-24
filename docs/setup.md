# Setup

## 1. Accounts

1. **AESO API key (free).** Register at <https://developer-apim.aeso.ca> and subscribe to the public API
   product. Copy the primary subscription key.
2. **Databricks Free Edition.** Sign up at <https://www.databricks.com/learn/free-edition>. Note your
   workspace URL (`https://<something>.cloud.databricks.com`).
3. **Personal access token.** In the workspace go to *Settings → Developer → Access tokens → Generate
   new token*.
4. **Databricks CLI.** Install it with `brew tap databricks/tap && brew install databricks`. Homebrew may
   ask you to trust the tap first (`brew trust databricks/tap`). Alternatively, use the installer at
   <https://docs.databricks.com/dev-tools/cli/install>. Then run
   `databricks auth login --host <workspace-url>`.

Copy `.env.example` to `.env`, fill it in, and run `set -a; source .env; set +a` in your shell.

## 2. Check the live API and record fixtures

```bash
pip install -e ".[dev]"
aeso-extract --local-dir ./sample snapshot
aeso-extract --local-dir ./sample daily --lookback-days 1
```

Open a file in `./sample/*/*` and compare the fields with the schemas in
`src/aeso_lakehouse/transforms/parsing.py`. The things to check:

- the report names under `return`
- the timestamp format
- the asset label format in `csd_assets`

Then replace the hand-written files in `tests/fixtures/` with trimmed copies of the real payloads (keep
the DST rows in `pool_price.json`), and run `pytest`.

## 3. Create the landing volume and deploy

```bash
aeso-extract init-landing                 # creates workspace.raw and the `landing` volume
databricks bundle validate -t dev
databricks bundle deploy -t dev
aeso-extract snapshot && aeso-extract daily
databricks bundle run -t dev refresh      # pipeline -> analysis views -> DQ summary -> grants
```

Check the results in the SQL editor:

```sql
SELECT date_mpt, COUNT(*) FROM workspace.dev_<user>_gold.fact_pool_price_hourly f
JOIN workspace.dev_<user>_gold.dim_datetime d USING (datetime_key) GROUP BY 1 ORDER BY 1;   -- 24/day (23/25 on DST days)
SELECT datetime_key, COUNT(*) FROM workspace.dev_<user>_gold.fact_pool_price_hourly GROUP BY 1 HAVING COUNT(*) > 1;  -- expect none
SELECT * FROM workspace.dev_<user>_gold.dq_daily_summary ORDER BY run_date_mpt DESC;
```

## 4. GitHub

Add three repository secrets under *Settings → Secrets and variables → Actions*: `AESO_API_KEY`,
`DATABRICKS_HOST` and `DATABRICKS_TOKEN`. After that:

- Pushes to `main` run CI, and the prod bundle deploys after CI passes.
- The snapshot and daily ingest workflows start on their own schedules.
- Run **Backfill** by hand for `pool_price`, `smp` and `load`, from `2020-01-01` to yesterday.

## 5. Dashboard

The dashboard is deployed by the bundle as **Alberta Power Market**. If the definition fails to import
or a widget renders wrong, fix it in the UI. Then run
`databricks bundle generate dashboard --existing-path <path> --resource market_overview` to write the
corrected JSON back to `dashboards/`.

## 6. Azure Functions (scheduled extraction)

1. Create an Azure account and install the CLI with `brew install azure-cli`. Then run `az login`.
   On an Intel Mac, Homebrew no longer ships the Python the CLI needs; install it from PyPI into a
   virtualenv instead (`pip install azure-cli`). If the subscription restricts regions (Azure for
   Students does), check that `LOCATION` is on its allowed list.
2. Run `azure/deploy.sh`, which is idempotent. It creates resource group `rg-alberta-power` in
   `canadacentral` (override with `RG=` / `LOCATION=`), registers the resource providers a new
   subscription lacks, deploys `azure/main.bicep`, copies the three
   secrets from `.env` into Key Vault, and builds and deploys the function code.
3. Check the logs: *Function app → Monitor* in the portal, or in Application Insights:
   `traces | where message has "landed" | order by timestamp desc`.
4. Redeploy code only: `CODE_ONLY=1 azure/deploy.sh`.
5. When the Databricks token is rotated, update the `databricks-token` secret in Key Vault (and the
   `DATABRICKS_TOKEN` GitHub secret used by CI), then restart the function app.
