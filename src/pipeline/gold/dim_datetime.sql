-- Hour-grain date dimension. Keyed on the UTC hour (unique even across DST changes);
-- calendar attributes are in Alberta local time. AESO reports in "hour ending" (HE01..HE24).
CREATE OR REFRESH MATERIALIZED VIEW ${aeso_catalog}.${aeso_gold_schema}.dim_datetime
COMMENT 'Hour-grain date/time dimension (2020-2030) keyed on UTC hour with Alberta calendar attributes'
TBLPROPERTIES ('delta.feature.timestampNtz' = 'supported')  -- Alberta local time is TIMESTAMP_NTZ
AS
WITH hours AS (
  SELECT explode(sequence(
    TIMESTAMP'2020-01-01 07:00:00',  -- 2020-01-01 00:00 MST
    TIMESTAMP'2031-01-01 06:00:00',
    INTERVAL 1 HOUR
  )) AS interval_start_utc
),
local_time AS (
  SELECT
    interval_start_utc,
    CAST(from_utc_timestamp(interval_start_utc, 'America/Edmonton') AS TIMESTAMP_NTZ) AS interval_start_mpt
  FROM hours
)
SELECT
  CAST(date_format(interval_start_utc, 'yyyyMMddHH') AS BIGINT)        AS datetime_key,
  interval_start_utc,
  interval_start_mpt,
  CAST(interval_start_mpt AS DATE)                                     AS date_mpt,
  hour(interval_start_mpt) + 1                                         AS hour_ending,
  -- When DST ends, 01:00 local happens twice; AESO labels the second one HE02*.
  ROW_NUMBER() OVER (PARTITION BY interval_start_mpt ORDER BY interval_start_utc) = 2
                                                                       AS is_repeated_dst_hour,
  date_format(interval_start_mpt, 'EEEE')                              AS day_name,
  dayofweek(interval_start_mpt)                                        AS day_of_week,  -- 1 = Sunday
  dayofweek(interval_start_mpt) IN (1, 7)                              AS is_weekend,
  month(interval_start_mpt)                                            AS month,
  date_format(interval_start_mpt, 'MMM')                               AS month_name,
  quarter(interval_start_mpt)                                          AS quarter,
  year(interval_start_mpt)                                             AS year,
  CASE
    WHEN month(interval_start_mpt) IN (12, 1, 2) THEN 'Winter'
    WHEN month(interval_start_mpt) IN (3, 4, 5)  THEN 'Spring'
    WHEN month(interval_start_mpt) IN (6, 7, 8)  THEN 'Summer'
    ELSE 'Fall'
  END                                                                  AS season,
  -- Alberta forward-market on-peak block: HE08-HE23, Monday to Saturday (holidays not excluded).
  dayofweek(interval_start_mpt) <> 1 AND hour(interval_start_mpt) + 1 BETWEEN 8 AND 23
                                                                       AS is_on_peak
FROM local_time;
