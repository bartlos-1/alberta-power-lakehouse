# Data model

```mermaid
erDiagram
    dim_datetime ||--o{ fact_pool_price_hourly : datetime_key
    dim_datetime ||--o{ fact_load_hourly : datetime_key
    dim_datetime ||--o{ fact_fuel_mix_hourly : datetime_key
    dim_datetime ||--o{ fact_generation_snapshot : datetime_key
    dim_fuel_type ||--o{ fact_fuel_mix_hourly : fuel_type
    dim_fuel_type ||--o{ fact_generation_snapshot : fuel_type
    dim_asset ||--o{ fact_generation_snapshot : asset_key

    dim_datetime {
        bigint datetime_key PK "yyyyMMddHH of the UTC hour"
        timestamp interval_start_utc
        timestamp_ntz interval_start_mpt
        date date_mpt
        int hour_ending "AESO HE01..HE24"
        boolean is_repeated_dst_hour
        boolean is_on_peak "HE08-HE23 Mon-Sat"
        string season
    }
    dim_asset {
        bigint asset_key PK "hash(asset_id, valid_from)"
        string asset_id "natural key"
        string asset_name
        string operating_status
        string pool_participant_name
        string fuel_type
        timestamp valid_from
        timestamp valid_to
        boolean is_current
    }
    dim_fuel_type {
        string fuel_type PK
        string fuel_group "Fossil / Renewable / Storage / Other"
        boolean is_renewable
    }
    fact_pool_price_hourly {
        bigint datetime_key FK
        double pool_price
        double forecast_pool_price
        double smp_time_weighted_avg
        boolean is_settled
    }
    fact_load_hourly {
        bigint datetime_key FK
        double actual_load_mw
        double forecast_load_mw
        double abs_pct_error
    }
    fact_fuel_mix_hourly {
        bigint datetime_key FK
        string fuel_type FK
        double avg_net_generation_mw
        double generation_share
        int snapshot_count
    }
    fact_generation_snapshot {
        bigint datetime_key FK
        timestamp effective_at_utc
        string asset_id
        bigint asset_key FK
        double net_generation_mw
        double capacity_factor
    }
```

## Grain and keys

| Table | Grain | Key | Source |
|---|---|---|---|
| `silver.pool_price` | settlement hour | `interval_start_utc` | pool price API, latest revision |
| `silver.smp` | each SMP change | `interval_start_utc` | system marginal price API |
| `silver.load` | hour | `interval_start_utc` | actual/forecast load API |
| `silver.fuel_mix_snapshot` | snapshot × fuel | `effective_at_utc, fuel_type` | CSD summary |
| `silver.interchange_snapshot` | snapshot × intertie | `effective_at_utc, path` | CSD summary |
| `silver.asset_generation_snapshot` | snapshot × asset | `effective_at_utc, asset_id` | CSD assets |
| `silver.asset_history` | asset version (SCD2) | `asset_id, __START_AT` | asset list |
| `gold.dim_datetime` | UTC hour, 2020–2030 | `datetime_key` | generated |
| `gold.fact_pool_price_hourly` | settlement hour | `datetime_key` | pool price + SMP |
| `gold.fact_load_hourly` | hour | `datetime_key` | load |
| `gold.fact_fuel_mix_hourly` | hour × fuel | `datetime_key, fuel_type` | snapshots averaged per hour |
| `gold.fact_generation_snapshot` | snapshot × asset | `effective_at_utc, asset_id` | snapshots + SCD2 join |
| `gold.dq_daily_summary` | day × table × expectation | | pipeline event log |

## Design notes

- **UTC keys, local attributes.** When daylight saving ends, Alberta repeats the 01:00 hour. Keying on
  local time would merge two real hours, so every key is UTC. Mountain time is only stored as an
  attribute. `is_repeated_dst_hour` marks the second 01:00, which AESO labels HE02*.
- **Hour ending.** AESO reports hours by their end ("HE08" means 07:00–08:00), so `hour_ending` is the
  local hour + 1.
- **Settled vs forecast price.** An hour's price is blank until it settles. Silver keeps
  `forecast_pool_price`, and the later pull that brings the settled price replaces the row
  (`is_settled = true`). Price analyses only use settled hours.
- **Load forecast.** For past hours the API returns AESO's latest forecast, not a frozen day-ahead
  one. On live data the error is only about 0.3% MAPE, so `v_load_forecast_accuracy` measures
  short-term forecast accuracy, not day-ahead accuracy.
- **SMP time weighting.** The system marginal price changes during the hour. The fact table stores a
  time-weighted average (each price weighted by how long it held), plus the min, max and number of
  changes. AESO splits intervals at hour boundaries, except for the interval still in effect, whose end
  is a 23:59 placeholder. Intervals are therefore capped at the end of their hour.
- **SCD Type 2 assets.** `AUTO CDC ... STORED AS SCD TYPE 2` opens a new version only when a tracked
  attribute changes, such as status or owner. `fact_generation_snapshot` joins each snapshot to the
  version valid at that time. Snapshots taken before the asset list was first pulled fall back to
  version 1, so the join never fans out and never drops rows.
- **Asset IDs in snapshots.** The live CSD feed uses plain asset IDs (`ACD1`), which match `asset_list`.
  The parser also accepts the `Name (ID)` labels shown on AESO's web report, as a safety net.
- **Shared assets.** A few assets (for example NX01) appear in the asset list once per pool participant.
  Silver keeps one row per `asset_id`: it takes the lowest participant ID and sets
  `has_multiple_participants`, so `asset_id` stays a valid SCD2 key.
- **Fuel technology.** The supply/demand summary reports gas by technology (`COGENERATION`,
  `COMBINED CYCLE`, `SIMPLE CYCLE`, `GAS FIRED STEAM`). The asset feed reports `GAS` with a sub-type
  such as `COMBINED_CYCLE`. Silver normalises both into `fuel_technology`, so both facts join the same
  `dim_fuel_type`. A contract test fails if AESO introduces a code that the dimension doesn't map.
- **Fuel shares.** Storage that is charging has negative output. It is excluded from the denominator so
  that the shares of producing fuels sum to 1.
