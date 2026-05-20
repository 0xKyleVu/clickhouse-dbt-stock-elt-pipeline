import argparse
import requests
import clickhouse_connect
import pandas as pd
from datetime import datetime, date, timedelta
import os
import time

# ─── Configuration ─────────────────────────────────────────────────────────────
TICKERS = ['AAPL', 'MSFT', 'GOOGL', 'TSLA']
CRYPTO_TICKERS = ['BTC']  # Alpha Vantage uses BTC (not BTC-USD)

AV_API_KEY = os.getenv('ALPHA_VANTAGE_API_KEY', 'demo')

CH_HOST = os.getenv('CLICKHOUSE_HOST', 'localhost')
CH_USER = os.getenv('CLICKHOUSE_USER', 'default')
CH_PASS = os.getenv('CLICKHOUSE_PASSWORD', 'password123')

AV_BASE_URL = 'https://www.alphavantage.co/query'


# ─── ClickHouse Client ─────────────────────────────────────────────────────────
def get_client():
    return clickhouse_connect.get_client(host=CH_HOST, username=CH_USER, password=CH_PASS)


# ─── Database Setup ────────────────────────────────────────────────────────────
def setup_database(client):
    print("Setting up database and tables...")
    client.command('CREATE DATABASE IF NOT EXISTS raw')
    client.command('''
        CREATE TABLE IF NOT EXISTS raw.stock_prices (
            symbol   String,
            date     Date,
            open     Float64,
            high     Float64,
            low      Float64,
            close    Float64,
            volume   UInt64
        ) ENGINE = MergeTree()
        ORDER BY (symbol, date)
    ''')
    print("Database setup complete.")


# ─── Incremental Helper ────────────────────────────────────────────────────────
def get_latest_dates(client) -> dict:
    """
    Query ClickHouse to find the latest date already stored for each symbol.
    Used only in daily incremental mode (no CLI dates provided).
    Returns: {'AAPL': date(2024, 5, 14), 'BTC-USD': date(2024, 5, 15)}
    """
    try:
        result = client.query("SELECT symbol, max(date) FROM raw.stock_prices GROUP BY symbol")
        return {row[0]: row[1] for row in result.result_rows}
    except Exception:
        return {}


def filter_new_rows(df: pd.DataFrame, symbol: str, latest_dates: dict) -> pd.DataFrame:
    """
    Filter dataframe to only keep rows NEWER than what's already in ClickHouse.
    If symbol is new (not in DB), keep all rows.
    """
    if symbol not in latest_dates:
        print(f"  -> New symbol '{symbol}' — loading all {len(df)} rows")
        return df

    cutoff = latest_dates[symbol]
    new_df = df[df['date'] > cutoff]
    skipped = len(df) - len(new_df)
    print(f"  -> Latest in DB: {cutoff} | Skipping {skipped} existing rows | {len(new_df)} new rows to insert")
    return new_df


# ─── Idempotency: Deduplication Before Insert ──────────────────────────────────
def delete_date_range(client, symbols: list, start_date: date, end_date: date):
    """
    Deletes any existing rows for the given symbols and date range in ClickHouse.
    This ensures idempotency — running the same date range twice never creates duplicates.

    ClickHouse ALTER TABLE DELETE creates an async heavyweight mutation.
    To ensure completion before insert, we:
      1. SET mutations_sync = 2 (wait for all replicas, works on single-node too)
      2. Execute the DELETE mutation on the session
      3. Poll system.mutations until no pending mutations remain for our table

    Note: In ClickHouse 26.x, 'SYSTEM SYNC MUTATIONS <table>' was removed.
    The correct approach is mutations_sync session setting + polling.
    """
    symbols_str = ", ".join(f"'{s}'" for s in symbols)
    start_str   = start_date.strftime('%Y-%m-%d')
    end_str     = end_date.strftime('%Y-%m-%d')

    print(f"\n[Idempotency] Deleting existing rows for [{start_str} → {end_str}] and {len(symbols)} symbols...")

    # mutations_sync=2 forces the session to wait until this mutation is done
    # before returning control to the caller (synchronous mutation execution).
    client.command("SET mutations_sync = 2")
    client.command(
        f"ALTER TABLE raw.stock_prices DELETE "
        f"WHERE symbol IN ({symbols_str}) "
        f"AND date BETWEEN '{start_str}' AND '{end_str}'"
    )

    # Secondary safeguard: poll system.mutations to confirm all mutations
    # for this table are fully done. Guards against any edge cases.
    print("[Idempotency] Verifying mutation completion via system.mutations...")
    max_wait_seconds = 60
    poll_interval    = 2
    elapsed          = 0
    while elapsed < max_wait_seconds:
        result = client.query(
            "SELECT count() FROM system.mutations "
            "WHERE database = 'raw' AND table = 'stock_prices' AND is_done = 0"
        )
        pending = result.result_rows[0][0]
        if pending == 0:
            break
        print(f"[Idempotency] {pending} mutation(s) still pending — waiting {poll_interval}s...")
        time.sleep(poll_interval)
        elapsed += poll_interval
    else:
        raise RuntimeError(
            f"[Idempotency] Timed out after {max_wait_seconds}s waiting for ClickHouse mutation to complete. "
            "Check system.mutations for errors."
        )

    print("[Idempotency] Deduplication complete. Safe to insert.")


# ─── Alpha Vantage Fetchers ────────────────────────────────────────────────────
def fetch_stock(symbol: str, output_size: str = 'compact') -> pd.DataFrame:
    """
    Fetch daily OHLCV for an equity ticker from Alpha Vantage.
    output_size: 'compact' = last 100 trading days (daily mode)
                 'full'    = full history since inception (backfill mode)
    """
    params = {
        'function': 'TIME_SERIES_DAILY',
        'symbol': symbol,
        'outputsize': output_size,
        'apikey': AV_API_KEY,
    }
    resp = requests.get(AV_BASE_URL, params=params, timeout=30)
    resp.raise_for_status()
    data = resp.json()

    if 'Time Series (Daily)' not in data:
        note = data.get('Note') or data.get('Information') or data
        raise ValueError(f"Unexpected response for {symbol}: {note}")

    series = data['Time Series (Daily)']
    rows = [
        {
            'symbol': symbol,
            'date':   datetime.strptime(date_str, '%Y-%m-%d').date(),
            'open':   float(ohlcv['1. open']),
            'high':   float(ohlcv['2. high']),
            'low':    float(ohlcv['3. low']),
            'close':  float(ohlcv['4. close']),
            'volume': int(ohlcv['5. volume']),
        }
        for date_str, ohlcv in series.items()
    ]
    return pd.DataFrame(rows).sort_values('date').reset_index(drop=True)


def fetch_crypto(symbol: str, market: str = 'USD', output_size: str = 'compact') -> pd.DataFrame:
    """
    Fetch daily OHLCV for a crypto ticker from Alpha Vantage.
    Note: Alpha Vantage crypto endpoint does not support outputsize param,
    it always returns the full history. We slice in memory to match behavior.
    """
    params = {
        'function': 'DIGITAL_CURRENCY_DAILY',
        'symbol': symbol,
        'market': market,
        'apikey': AV_API_KEY,
    }
    resp = requests.get(AV_BASE_URL, params=params, timeout=30)
    resp.raise_for_status()
    data = resp.json()

    if 'Time Series (Digital Currency Daily)' not in data:
        note = data.get('Note') or data.get('Information') or data
        raise ValueError(f"Unexpected response for {symbol}: {note}")

    series = data['Time Series (Digital Currency Daily)']
    rows = [
        {
            'symbol': f'{symbol}-{market}',
            'date':   datetime.strptime(date_str, '%Y-%m-%d').date(),
            'open':   float(ohlcv['1. open']),
            'high':   float(ohlcv['2. high']),
            'low':    float(ohlcv['3. low']),
            'close':  float(ohlcv['4. close']),
            'volume': int(float(ohlcv.get('5. volume', 0))),
        }
        for date_str, ohlcv in series.items()
    ]
    df = pd.DataFrame(rows).sort_values('date').reset_index(drop=True)

    # For compact parity in daily mode, trim to last 100 rows
    if output_size == 'compact':
        df = df.tail(100).reset_index(drop=True)

    return df


# ─── Mode 1: Daily Incremental (No Dates Provided) ────────────────────────────
def run_incremental(client):
    """
    Standard daily run: fetches recent data (compact) and inserts only
    rows that are newer than the latest date already in ClickHouse.
    """
    print("\n=== Mode: Daily Incremental ===")
    latest_dates = get_latest_dates(client)
    if latest_dates:
        print(f"Incremental mode: Found existing data for {list(latest_dates.keys())}")
    else:
        print("First run: No existing data — performing full load")

    all_data = []

    for symbol in TICKERS:
        print(f"\nFetching equity: {symbol} (compact)...")
        try:
            df = fetch_stock(symbol, output_size='compact')
            new_df = filter_new_rows(df, symbol, latest_dates)
            if len(new_df) > 0:
                all_data.append(new_df)
            else:
                print(f"  -> No new data for {symbol} — already up to date!")
        except Exception as e:
            print(f"  -> ERROR fetching {symbol}: {e}")
        time.sleep(13)  # Alpha Vantage free tier: 5 requests/min

    for symbol in CRYPTO_TICKERS:
        full_symbol = f"{symbol}-USD"
        print(f"\nFetching crypto: {full_symbol} (compact)...")
        try:
            df = fetch_crypto(symbol, market='USD', output_size='compact')
            new_df = filter_new_rows(df, full_symbol, latest_dates)
            if len(new_df) > 0:
                all_data.append(new_df)
            else:
                print(f"  -> No new data for {full_symbol} — already up to date!")
        except Exception as e:
            print(f"  -> ERROR fetching {full_symbol}: {e}")
        time.sleep(13)

    _insert_all(client, all_data)


# ─── Mode 2: Backfill (Date Range Provided) ───────────────────────────────────
def run_backfill(client, start_date: date, end_date: date):
    """
    Backfill mode: fetch the FULL history from Alpha Vantage for each ticker
    (just 1 API call per symbol), filter in memory to [start_date, end_date],
    delete any existing rows for that window (idempotency), then insert.
    """
    print(f"\n=== Mode: Backfill [{start_date} → {end_date}] ===")

    all_symbols = TICKERS + [f"{s}-USD" for s in CRYPTO_TICKERS]
    all_data = []

    for symbol in TICKERS:
        print(f"\nFetching equity: {symbol} (full history for backfill)...")
        try:
            try:
                df = fetch_stock(symbol, output_size='full')
            except Exception as inner_e:
                if "premium feature" in str(inner_e):
                    print(f"  -> [Free Key Detection] 'full' is a premium feature. Sleeping 2s to clear burst rate limits, then falling back to 'compact'...")
                    time.sleep(2)
                    df = fetch_stock(symbol, output_size='compact')
                else:
                    raise inner_e
            
            # Filter to the requested date window
            window_df = df[(df['date'] >= start_date) & (df['date'] <= end_date)].copy()
            print(f"  -> {len(df)} total rows fetched | {len(window_df)} rows in requested window")
            if not window_df.empty:
                all_data.append(window_df)
        except Exception as e:
            print(f"  -> ERROR fetching {symbol}: {e}")
        time.sleep(13)

    for symbol in CRYPTO_TICKERS:
        full_symbol = f"{symbol}-USD"
        print(f"\nFetching crypto: {full_symbol} (full history for backfill)...")
        try:
            # Crypto always returns full history, output_size='full' just skips tail()
            df = fetch_crypto(symbol, market='USD', output_size='full')
            window_df = df[(df['date'] >= start_date) & (df['date'] <= end_date)].copy()
            print(f"  -> {len(df)} total rows fetched | {len(window_df)} rows in requested window")
            if not window_df.empty:
                all_data.append(window_df)
        except Exception as e:
            print(f"  -> ERROR fetching {full_symbol}: {e}")
        time.sleep(13)

    if all_data:
        # Deduplicate BEFORE inserting (idempotency guarantee)
        delete_date_range(client, all_symbols, start_date, end_date)
        _insert_all(client, all_data)
    else:
        print("\nNo data found for the requested date range. Nothing inserted.")


# ─── Shared Insert Helper ──────────────────────────────────────────────────────
def _insert_all(client, all_data: list):
    if not all_data:
        print("\nAll symbols are up to date! No new data to insert.")
        return

    final_df = pd.concat(all_data, ignore_index=True)
    # Ensure correct column order matching ClickHouse schema
    final_df = final_df[['symbol', 'date', 'open', 'high', 'low', 'close', 'volume']]
    print(f"\nInserting {len(final_df)} rows into ClickHouse raw.stock_prices...")
    client.insert_df('raw.stock_prices', final_df)
    print(f"Done! Successfully inserted {len(final_df)} rows.")


# ─── CLI Entry Point ───────────────────────────────────────────────────────────
def parse_args():
    parser = argparse.ArgumentParser(
        description='Stock price ingestion script. '
                    'Run without date args for daily incremental mode. '
                    'Provide --start-date and --end-date for idempotent backfill.'
    )
    parser.add_argument(
        '--start-date',
        type=lambda s: datetime.strptime(s, '%Y-%m-%d').date(),
        default=None,
        metavar='YYYY-MM-DD',
        help='Start date for backfill range (inclusive). Requires --end-date.'
    )
    parser.add_argument(
        '--end-date',
        type=lambda s: datetime.strptime(s, '%Y-%m-%d').date(),
        default=None,
        metavar='YYYY-MM-DD',
        help='End date for backfill range (inclusive). Requires --start-date.'
    )
    return parser.parse_args()


def main():
    args = parse_args()

    # Validate: either both dates or neither
    if (args.start_date is None) != (args.end_date is None):
        raise SystemExit("ERROR: --start-date and --end-date must be provided together.")
    if args.start_date and args.end_date and args.start_date > args.end_date:
        raise SystemExit(
            f"ERROR: --start-date ({args.start_date}) cannot be after --end-date ({args.end_date})."
        )

    client = get_client()
    setup_database(client)

    if args.start_date is not None:
        # Backfill mode: idempotent, date-range-aware
        run_backfill(client, args.start_date, args.end_date)
    else:
        # Daily incremental mode (default Airflow run)
        run_incremental(client)


if __name__ == '__main__':
    main()
