{{ config(materialized='table', schema='core') }}

WITH date_spine AS (
    SELECT 
        toDate('2020-01-01') + number AS date
    FROM numbers(4000) -- Generates dates for ~10 years
)

SELECT
    date AS date_key,
    toYear(date) AS year,
    toMonth(date) AS month,
    toDayOfMonth(date) AS day,
    toQuarter(date) AS quarter,
    toDayOfWeek(date) AS day_of_week,
    formatDateTime(date, '%M') AS month_name,
    formatDateTime(date, '%W') AS day_name
FROM date_spine
WHERE date <= toDate('2030-12-31')
