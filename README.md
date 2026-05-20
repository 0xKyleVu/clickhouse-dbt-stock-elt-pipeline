# Automated End-to-End Stock ELT Pipeline

A fully containerized **ELT (Extract, Load, Transform) data pipeline** that automates stock and cryptocurrency market data collection, handles complex data quality validation, transforms raw records into optimized analytical star schemas, and serves interactive visualizations with statistical anomaly detection.

---

## Tech Stack

* **Ingestion:** Python (`pandas`, `requests`, `clickhouse-connect`) utilizing **Incremental Loading** to query ClickHouse for current high watermarks and fetch/insert only fresh records.
* **Data Warehouse:** **ClickHouse** - Column-oriented, high-performance analytical database engine providing sub-millisecond execution speeds for heavy aggregation.
* **Transformation Layer:** **dbt (data build tool)** - Leverages modern software engineering practices (modular SQL, version control, automated testing) with staging, dimensional core (star schema), and mart layers.
* **Orchestration Engine:** **Apache Airflow 2.7.2** - Manages scheduled, dependency-aware workflows, handles automatic retries, and records full runtime telemetry.
* **Visualization Platform:** **Streamlit + Plotly** - Interactive multi-tab dashboard displaying premium dark-themed candlestick charts, volume subplots, and statistical outliers.
* **Infrastructure:** Fully containerized architecture using **Docker Compose** for consistent, environment-agnostic execution.

---

## Architecture
![System Architecture](architecture/architecture.png)


---

## Getting Started

### Prerequisites

* Docker & Docker Compose installed.
* An Alpha Vantage API Key (Get a free one [here](https://www.alphavantage.co/support/#api-key)).

### Installation & Setup

1. **Clone the repository & enter directory:**
   ```bash
   git clone <your-repo-url>
   cd capstone-project
   ```
2. **Configure environment variables:**
   Create a `.env` file in the root directory:
   ```env
   ALPHA_VANTAGE_API_KEY=your_actual_api_key_here
   CLICKHOUSE_HOST=clickhouse
   CLICKHOUSE_USER=default
   CLICKHOUSE_PASSWORD=password123
   ```
3. **Launch the multi-container platform:**
   ```bash
   docker-compose up -d
   ```

   This launches all necessary services:* **ClickHouse Server:** Columnar analytical storage.
   * **Postgres:** Meta-store backend for Airflow.
   * **Airflow Webserver & Scheduler:** Pipeline orchestration.
   * **Streamlit Dashboard:** Visualization front-end.

---

## Port Configuration & Web UI Access

| Service                       | Address                                     | Description                                                  |
| ----------------------------- | ------------------------------------------- | ------------------------------------------------------------ |
| **Airflow UI**          | [http://localhost:8080](http://localhost:8080) | Pipelines monitor, trigger manual runs, read execution logs. |
| **Streamlit Dashboard** | [http://localhost:8501](http://localhost:8501) | Main analytics dashboard (Candlesticks, Anomalies).          |
| **ClickHouse Server**   | `localhost:8123` (HTTP)                   | Port for SQL clients (e.g., DBeaver) or REST API queries.    |

---

## Dashboard Interface Overview

The Streamlit interface offers a unified multi-tab experience styled using custom CSS:

* **Price Chart Tab:** Features high-performance interactive candlestick plots overlaid with SMA curves. Below the main chart is a synchronized volume subplot colored by close/open delta, and vertical legend details positioned to avoid any layout overlap.
* **Anomaly Report Tab:** Identifies market volatility highlights, providing deviation indicators (\sigma) and event summaries.
* **Multi-Symbol Comparison Tab:** Normalizes performance to 100% to evaluate equity yield side-by-side, paired with frequency charts of historical spikes.
