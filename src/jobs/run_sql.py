# Databricks notebook source
# MAGIC %md
# MAGIC # Run SQL files
# MAGIC Executes every `.sql` file in a folder (sorted by name), substituting `${aeso_*}`
# MAGIC placeholders with this job's parameters. Used for the analysis views and grants,
# MAGIC which live outside the pipeline so they can be changed without a pipeline refresh.

# COMMAND ----------

import os
import re

dbutils.widgets.text("sql_dir", "")
dbutils.widgets.text("aeso_catalog", "workspace")
dbutils.widgets.text("aeso_bronze_schema", "bronze")
dbutils.widgets.text("aeso_silver_schema", "silver")
dbutils.widgets.text("aeso_gold_schema", "gold")
dbutils.widgets.dropdown("continue_on_error", "false", ["true", "false"])

params = {k: dbutils.widgets.get(k) for k in
          ("aeso_catalog", "aeso_bronze_schema", "aeso_silver_schema", "aeso_gold_schema")}
continue_on_error = dbutils.widgets.get("continue_on_error") == "true"

# Notebook tasks run from the bundle's workspace copy; sql_dir is relative to this notebook.
notebook_dir = os.path.dirname(
    dbutils.notebook.entry_point.getDbutils().notebook().getContext().notebookPath().get()
)
sql_dir = os.path.normpath(os.path.join("/Workspace" + notebook_dir, dbutils.widgets.get("sql_dir")))

# COMMAND ----------

def render(sql: str) -> str:
    def sub(m):
        key = m.group(1)
        if key not in params:
            raise KeyError(f"Unknown placeholder ${{{key}}}")
        return params[key]
    return re.sub(r"\$\{(\w+)\}", sub, sql)


def statements(sql: str):
    # Strip line comments, then split on semicolons (our SQL files never use ';' in literals).
    no_comments = "\n".join(line.split("--", 1)[0] for line in sql.splitlines())
    return [s.strip() for s in no_comments.split(";") if s.strip()]


failures = []
for name in sorted(f for f in os.listdir(sql_dir) if f.endswith(".sql")):
    with open(os.path.join(sql_dir, name)) as fh:
        for stmt in statements(render(fh.read())):
            try:
                spark.sql(stmt)
                print(f"OK   {name}: {stmt.splitlines()[0][:100]}")
            except Exception as e:  # noqa: BLE001
                print(f"FAIL {name}: {stmt.splitlines()[0][:100]}\n     {e}")
                failures.append(name)

if failures and not continue_on_error:
    raise RuntimeError(f"{len(failures)} statement(s) failed: {sorted(set(failures))}")
