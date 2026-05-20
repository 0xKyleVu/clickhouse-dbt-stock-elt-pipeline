{{ config(materialized='view', schema='staging') }}

WITH raw_data AS (
    SELECT
        symbol,
        CAST(date AS Date) AS trading_date,
        CAST(open AS Float64) AS open_price,
        CAST(high AS Float64) AS high_price,
        CAST(low AS Float64) AS low_price,
        CAST(close AS Float64) AS close_price,
        CAST(volume AS UInt64) AS volume,
        -- Deduplication logic: pick the latest row for each symbol/date
        ROW_NUMBER() OVER (PARTITION BY symbol, date ORDER BY date DESC) as rn
    FROM raw.stock_prices
)

SELECT
    symbol,
    trading_date,
    open_price,
    high_price,
    low_price,
    close_price,
    volume
FROM raw_data
WHERE rn = 1
