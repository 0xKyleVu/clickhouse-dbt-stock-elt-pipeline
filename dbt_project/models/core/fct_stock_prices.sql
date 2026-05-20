{{ config(
    materialized='incremental',
    unique_key='price_key',
    schema='core'
) }}

SELECT
    sipHash64(concat(symbol, toString(trading_date))) AS price_key,
    symbol,
    trading_date AS date_key,
    open_price,
    high_price,
    low_price,
    close_price,
    volume
FROM {{ ref('stg_stock_prices') }}

{% if is_incremental() %}
-- On incremental runs, only process dates newer than the latest in the fact table
WHERE trading_date > (SELECT max(date_key) FROM {{ this }})
{% endif %}
