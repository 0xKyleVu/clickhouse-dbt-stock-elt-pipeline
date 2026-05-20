from airflow import DAG
from airflow.operators.bash import BashOperator
from datetime import datetime, timedelta

# ─── Default Arguments ─────────────────────────────────────────────────────────
default_args = {
    'owner': 'antigravity',
    # If a task fails, do NOT block subsequent days from running.
    # We want each day's run to be independent — a failure on Monday
    # shouldn't prevent Tuesday from executing.
    'depends_on_past': False,
    # Start date of the pipeline's logical calendar. Airflow will backfill
    # any days between start_date and today if catchup=True.
    # Set to 2026-01-01 to cover YTD history in case a full backfill is needed.
    'start_date': datetime(2026, 1, 1),
    'email_on_failure': False,
    'email_on_retry': False,
    # Retry once after 5 minutes if any task fails (transient API errors, etc.)
    'retries': 1,
    'retry_delay': timedelta(minutes=5),
}

# ─── DAG Definition ────────────────────────────────────────────────────────────
with DAG(
    'stock_market_pipeline',
    default_args=default_args,
    description='Stock market ELT pipeline: Alpha Vantage → ClickHouse (raw) → dbt (core/marts)',
    # Run once per day at midnight UTC
    schedule_interval='@daily',
    # catchup=True: Airflow will automatically schedule a run for every day
    # between start_date and today if the pipeline was offline. Each run
    # passes its own {{ ds }} (logical execution date), making every run
    # fully idempotent and independent.
    catchup=True,
    # Limit concurrent backfill runs to 3 to avoid hammering Alpha Vantage API
    max_active_runs=3,
    tags=['stock', 'clickhouse', 'dbt'],
) as dag:

    # ── Task 1: Idempotent Ingestion ───────────────────────────────────────────
    # Passes {{ ds }} (YYYY-MM-DD string of the logical execution date) as both
    # start and end date. This means:
    #   - For a normal daily run, it loads exactly that one trading day.
    #   - For a caught-up backfill, each historical day gets its own isolated run.
    #   - Re-running (retry/manual trigger) for the same {{ ds }} is always safe:
    #     the script will delete+re-insert only that day's rows (idempotent).
    t1 = BashOperator(
        task_id='fetch_stock_prices',
        bash_command=(
            'cd /app && python src/ingestion/fetch_prices.py '
            '--start-date {{ ds }} '
            '--end-date {{ ds }}'
        ),
    )

    # ── Task 2: dbt Run ────────────────────────────────────────────────────────
    # Recomputes all derived tables (staging, core, marts) after ingestion.
    # Using /tmp paths to avoid Docker volume permission issues.
    t2 = BashOperator(
        task_id='dbt_run',
        bash_command=(
            'cd /app/dbt_project && dbt run '
            '--profiles-dir /app/dbt_project/.dbt '
            '--log-path /tmp/dbt_logs '
            '--target-path /tmp/dbt_target'
        ),
    )

    # ── Task 3: dbt Snapshot ───────────────────────────────────────────────────
    # Captures SCD Type 2 dimensional changes in stock metadata.
    # Must run AFTER dbt run so the dim tables are up to date.
    t3 = BashOperator(
        task_id='dbt_snapshot',
        bash_command=(
            'cd /app/dbt_project && dbt snapshot '
            '--profiles-dir /app/dbt_project/.dbt '
            '--log-path /tmp/dbt_logs '
            '--target-path /tmp/dbt_target'
        ),
    )

    # ── Task 4: dbt Test ───────────────────────────────────────────────────────
    # Runs all 11 data quality tests after transformation.
    # If any test fails, the DAG run is marked as failed for this day.
    t4 = BashOperator(
        task_id='dbt_test',
        bash_command=(
            'cd /app/dbt_project && dbt test '
            '--profiles-dir /app/dbt_project/.dbt '
            '--log-path /tmp/dbt_logs '
            '--target-path /tmp/dbt_target'
        ),
    )

    # ── Task Dependencies ──────────────────────────────────────────────────────
    # Ingest → Transform → Snapshot SCD2 → Validate
    t1 >> t2 >> t3 >> t4
