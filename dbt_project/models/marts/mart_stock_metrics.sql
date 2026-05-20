{{ config(
    materialized='incremental',
    unique_key='metric_key',
    schema='marts'
) }}

WITH fact_prices AS (
    SELECT * FROM {{ ref('fct_stock_prices') }}
    {% if is_incremental() %}
        -- Optimization: To calculate window functions (like moving averages) correctly,
        -- we must include a sliding lookback window of 30 days. Otherwise, window functions
        -- would only run on the single daily incremental row and yield incorrect mathematical calculations.
        WHERE date_key >= (SELECT max(date_key) - 30 FROM {{ this }})
    {% endif %}
),

basic_metrics AS (
    SELECT
        symbol,
        date_key,
        close_price,
        -- 5-Day Simple Moving Average
        avg(close_price) OVER (PARTITION BY symbol ORDER BY date_key ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS sma_5,
        -- 20-Day Simple Moving Average
        avg(close_price) OVER (PARTITION BY symbol ORDER BY date_key ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS sma_20,
        -- 20-Day Standard Deviation
        stddevPop(close_price) OVER (PARTITION BY symbol ORDER BY date_key ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS stddev_20,
        
        -- MACD components (12 and 26 period SMAs)
        avg(close_price) OVER (PARTITION BY symbol ORDER BY date_key ROWS BETWEEN 11 PRECEDING AND CURRENT ROW) AS sma_12,
        avg(close_price) OVER (PARTITION BY symbol ORDER BY date_key ROWS BETWEEN 25 PRECEDING AND CURRENT ROW) AS sma_26
    FROM fact_prices
),

macd_calc AS (
    SELECT
        *,
        sma_12 - sma_26 AS macd_line
    FROM basic_metrics
),

macd_final AS (
    SELECT
        *,
        avg(macd_line) OVER (PARTITION BY symbol ORDER BY date_key ROWS BETWEEN 8 PRECEDING AND CURRENT ROW) AS signal_line
    FROM macd_calc
),

rsi_raw AS (
    SELECT
        symbol,
        date_key,
        close_price,
        close_price - lagInFrame(close_price, 1) OVER (PARTITION BY symbol ORDER BY date_key) AS price_change
    FROM fact_prices
),

rsi_gains_losses AS (
    SELECT
        *,
        CASE WHEN price_change > 0 THEN price_change ELSE 0 END AS gain,
        CASE WHEN price_change < 0 THEN -price_change ELSE 0 END AS loss
    FROM rsi_raw
),

rsi_averages AS (
    SELECT
        symbol,
        date_key,
        avg(gain) OVER (PARTITION BY symbol ORDER BY date_key ROWS BETWEEN 13 PRECEDING AND CURRENT ROW) AS avg_gain,
        avg(loss) OVER (PARTITION BY symbol ORDER BY date_key ROWS BETWEEN 13 PRECEDING AND CURRENT ROW) AS avg_loss
    FROM rsi_gains_losses
),

rsi_final AS (
    SELECT
        symbol,
        date_key,
        CASE 
            WHEN avg_loss = 0 THEN 100 
            ELSE 100 - (100 / (1 + (avg_gain / avg_loss))) 
        END AS rsi_14
    FROM rsi_averages
),

final AS (
    SELECT
        m.*,
        m.macd_line - m.signal_line AS macd_histogram,
        r.rsi_14,
        -- Anomaly Detection Logic: Price is more than 2 standard deviations away from the 20-day SMA
        CASE 
            WHEN m.stddev_20 > 0 AND abs(m.close_price - m.sma_20) > (2 * m.stddev_20) THEN 1
            ELSE 0
        END AS is_anomaly,
        -- Direction of anomaly
        CASE
            WHEN m.stddev_20 > 0 AND (m.close_price - m.sma_20) > (2 * m.stddev_20) THEN 'High'
            WHEN m.stddev_20 > 0 AND (m.sma_20 - m.close_price) > (2 * m.stddev_20) THEN 'Low'
            ELSE 'Normal'
        END AS anomaly_type
    FROM macd_final m
    LEFT JOIN rsi_final r
        ON m.symbol = r.symbol AND m.date_key = r.date_key
),

final_select AS (
    SELECT 
        sipHash64(concat(symbol, toString(date_key))) AS metric_key,
        symbol,
        date_key,
        close_price,
        sma_5,
        sma_20,
        stddev_20,
        macd_line,
        signal_line,
        macd_histogram,
        rsi_14,
        is_anomaly,
        anomaly_type
    FROM final
)

SELECT * FROM final_select
{% if is_incremental() %}
    -- Filter to strictly keep and append only the new rows to avoid overlaps and duplicates
    WHERE date_key > (SELECT max(date_key) FROM {{ this }})
{% endif %}
