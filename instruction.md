# Project Instructions: Stock Price Data Warehouse

This document outlines the steps required to implement the Stock Price Data Warehouse project. Use this as a checklist for development.

## Phase 1: Infrastructure & Environment
1. **Docker Multi-Container Setup**:
    - Create `docker-compose.yml`:
        - `clickhouse`: Database server.
        - `pipeline`: Custom Python image for ingestion and dbt.
    - Create `Dockerfile` for the `pipeline` service.
2. **Implement Data Ingestion**:
    - Create `src/ingestion/fetch_prices.py`.
    - Functionality: Fetch daily OHLCV and load to ClickHouse.
    - Execution: Run via `docker-compose run pipeline python src/ingestion/fetch_prices.py`.
3. **Phase 1 Validation**:
    - Run `docker-compose exec clickhouse clickhouse-client --query "SELECT count() FROM raw.stock_prices"`
    - Verify that data for symbols (AAPL, MSFT, etc.) is present.

## Phase 2: dbt Setup
1. **Initialize dbt**:
    - Run `dbt init dbt_project` (select `clickhouse` adapter).
    - Configure `profiles.yml` to point to `localhost:8123` (default ClickHouse port).
2. **Define Staging Models**:
    - Create `models/staging/stg_stock_prices.sql`.
    - Use `Final` or specific engines if necessary, but standard SQL is usually fine.
    - Map raw columns to standardized names (`symbol`, `date`, `open`, `high`, `low`, `close`, `volume`).
3. **Phase 2 Validation**:
    - Run `dbt test`.
    - Manually query `staging.stg_stock_prices` to ensure types are correctly cast.
3. **Define Star Schema Models**:
    - `models/core/dim_stocks.sql`: Unique list of tickers and metadata.
    - `models/core/dim_date.sql`: Date dimension with year, month, day, quarter, day_of_week.
    - `models/core/fct_stock_prices.sql`: Fact table joined with dimensions.

## Phase 3: Analytics & Anomalies
1. **Compute Moving Averages**:
    - Create `models/marts/mart_stock_metrics.sql`.
    - Use `AVG(...) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN ...)` for 5-day and 20-day SMA.
2. **Identify Anomalies**:
    - Calculate rolling standard deviation.
    - Add boolean flags: `is_anomaly_high`, `is_anomaly_low`.
    - Threshold: $|Price - SMA_{20}| > 2 \times \sigma_{20}$.
3. **Phase 3 Validation**:
    - Query `marts.mart_stock_metrics` for a specific ticker.
    - Verify that `moving_avg_20` is calculated correctly.
    - Check if any `is_anomaly` flags are TRUE and if they make sense.

## Phase 4: Validation & Documentation
1. **Data Quality**:
    - Add dbt tests (uniqueness, not_null) in `schema.yml`.
    - Verify that no duplicate (symbol, date) pairs exist in the fact table.
2. **Final Walkthrough**:
    - Document the project in `README.md`.
    - Generate dbt docs.
