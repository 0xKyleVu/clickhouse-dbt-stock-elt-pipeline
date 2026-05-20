import streamlit as st
import pandas as pd
import clickhouse_connect
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import plotly.express as px
import os
from datetime import datetime, timedelta
from dotenv import load_dotenv

load_dotenv()

# ─── Page Config ──────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Stock Analytics Dashboard",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded"
)

# ─── Custom CSS ───────────────────────────────────────────────────────────────
st.markdown("""
<style>
    /* Main background */
    .stApp { background-color: #0d1117; }
    
    /* Metric cards */
    [data-testid="metric-container"] {
        background: linear-gradient(135deg, #161b22 0%, #1c2128 100%);
        border: 1px solid #30363d;
        border-radius: 12px;
        padding: 16px;
    }
    [data-testid="metric-container"] label { color: #8b949e !important; font-size: 0.8rem; }
    [data-testid="metric-container"] [data-testid="stMetricValue"] { color: #e6edf3 !important; font-size: 1.6rem; font-weight: 700; }
    [data-testid="metric-container"] [data-testid="stMetricDelta"] { font-size: 0.85rem; }

    /* Sidebar */
    [data-testid="stSidebar"] { background-color: #161b22; border-right: 1px solid #30363d; }
    
    /* Tabs styling as modern pills */
    .stTabs [data-baseweb="tab-list"] {
        background-color: #161b22;
        border-radius: 8px;
        padding: 6px;
        border: 1px solid #30363d;
    }
    .stTabs [data-baseweb="tab"] {
        color: #8b949e;
        border-radius: 6px;
        padding: 8px 16px;
        border-bottom: none !important;
    }
    .stTabs [aria-selected="true"] {
        background-color: #1f6feb !important;
        color: white !important;
        font-weight: bold;
    }
    /* Completely hide the orange highlight line below tabs */
    div[data-baseweb="tab-border-highlight"] {
        display: none !important;
    }
    .stTabs [role="tablist"] {
        border-bottom: none !important;
    }
    
    /* Titles */
    h1, h2, h3 { color: #e6edf3 !important; }
    p, span { color: #c9d1d9; }

    /* Anomaly badge */
    .anomaly-high { color: #f85149; font-weight: bold; }
    .anomaly-low { color: #3fb950; font-weight: bold; }
</style>
""", unsafe_allow_html=True)

# ─── ClickHouse Connection ─────────────────────────────────────────────────────
@st.cache_resource
def get_client():
    return clickhouse_connect.get_client(
        host=os.getenv('CLICKHOUSE_HOST', 'localhost'),
        port=8123,
        username=os.getenv('CLICKHOUSE_USER', 'default'),
        password=os.getenv('CLICKHOUSE_PASSWORD', 'password123')
    )

@st.cache_data(ttl=300)
def load_metrics_data():
    client = get_client()
    query = "SELECT * FROM default_marts.mart_stock_metrics ORDER BY symbol, date_key"
    return client.query_df(query)

@st.cache_data(ttl=300)
def load_ohlcv_data():
    client = get_client()
    query = "SELECT * FROM default_core.fct_stock_prices ORDER BY symbol, date_key"
    return client.query_df(query)

@st.cache_data(ttl=10)
def load_stocks_metadata():
    client = get_client()
    query = "SELECT * FROM default_core.dim_stocks ORDER BY symbol, dbt_valid_from"
    return client.query_df(query)


# ─── Color Palette ─────────────────────────────────────────────────────────────
COLORS = {
    'AAPL': '#00d4ff', 'MSFT': '#7ee787', 'GOOGL': '#ffa657',
    'TSLA': '#f85149', 'BTC-USD': '#d2a8ff'
}
def get_color(symbol): return COLORS.get(symbol, '#58a6ff')

# ─── Sidebar ───────────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown("## 📊 Stock Analytics")
    st.markdown("---")

    try:
        df_metrics = load_metrics_data()
        df_ohlcv   = load_ohlcv_data()
        df_stocks  = load_stocks_metadata()
        symbols    = sorted(df_metrics['symbol'].unique())
        data_ok    = True
    except Exception as e:
        st.error(f"Connection error: {e}")
        data_ok = False
        df_metrics, df_ohlcv, df_stocks, symbols = None, None, None, []

    selected_symbol = st.selectbox("🔍 Select Ticker", symbols)

    if data_ok and df_stocks is not None and not df_stocks.empty:
        active_meta = df_stocks[(df_stocks['symbol'] == selected_symbol) & (df_stocks['is_current'] == 1)]
        if not active_meta.empty:
            meta = active_meta.iloc[0]
            st.markdown("---")
            st.markdown(f"### 🏢 {meta['company_name']}")
            st.markdown(f"**Asset Class:** {meta['asset_class']}")
            st.markdown(f"**Sector:** {meta['sector']}")
            st.markdown(f"**Industry:** {meta['industry']}")

    st.markdown("---")
    st.markdown("**Data Source:** Alpha Vantage")
    st.markdown("**Warehouse:** ClickHouse")
    st.markdown("**Transform:** dbt")
    st.markdown("**Orchestration:** Apache Airflow")
    st.markdown("---")
    st.caption("Auto-refreshes every 5 minutes")

# ─── Main Content ──────────────────────────────────────────────────────────────
st.markdown(f"# 📈 {selected_symbol} — Market Analytics Dashboard")

if not data_ok:
    st.error("Cannot connect to ClickHouse. Make sure the containers are running.")
    st.stop()

# Filter data for selected symbol
sym_metrics = df_metrics[df_metrics['symbol'] == selected_symbol].copy()
sym_ohlcv   = df_ohlcv[df_ohlcv['symbol'] == selected_symbol].copy()

if sym_metrics.empty:
    st.warning(f"No data found for {selected_symbol}.")
    st.stop()

# Merge OHLCV with metrics
# Merge OHLCV with metrics
sym_full = sym_ohlcv.merge(
    sym_metrics[['date_key', 'sma_5', 'sma_20', 'stddev_20', 'is_anomaly', 'anomaly_type', 'macd_line', 'signal_line', 'macd_histogram', 'rsi_14']],
    on='date_key', how='left'
)

# ─── KPI Row ──────────────────────────────────────────────────────────────────
last  = sym_full.iloc[-1]
prev  = sym_full.iloc[-2]
delta = ((last['close_price'] - prev['close_price']) / prev['close_price']) * 100
total_anomalies = int((sym_metrics['is_anomaly'] == 1).sum())
high_anom = int(((sym_metrics['anomaly_type'] == 'High')).sum())
low_anom  = int(((sym_metrics['anomaly_type'] == 'Low')).sum())

col1, col2, col3, col4, col5 = st.columns(5)
col1.metric("Last Close",    f"${last['close_price']:,.2f}", f"{delta:+.2f}%")
col2.metric("SMA 5",         f"${last['sma_5']:,.2f}")
col3.metric("SMA 20",        f"${last['sma_20']:,.2f}")
col4.metric("Anomalies 🔴",  total_anomalies, f"{high_anom} High")
col5.metric("Volatility",    f"{last['stddev_20']:,.2f}", f"-{low_anom} Low")

st.markdown("---")

# ─── Tabs ──────────────────────────────────────────────────────────────────────
tab1, tab2, tab3, tab4 = st.tabs(["🕯️ Price Chart", "⚠️ Anomaly Report", "📊 Multi-Symbol Comparison", "📜 Historical Metadata"])

# ── Tab 1: Candlestick Chart ──────────────────────────────────────────────────
with tab1:
    st.markdown("### 🕯️ Candlestick & Volume Chart")
    
    # Horizontal control panel with clean spacing (no redundant emojis, no word wrapping, padded for tooltip icons)
    col_c1, col_c2, col_c3, col_c4, col_c5, _ = st.columns([1.3, 1.4, 1.6, 1.3, 1.3, 3.1])
    with col_c1:
        show_sma5  = st.checkbox("SMA 5",  value=True, key="chk_sma5", help="5-day Simple Moving Average: Tracks short-term price trends over the last week.")
    with col_c2:
        show_sma20 = st.checkbox("SMA 20", value=True, key="chk_sma20", help="20-day Simple Moving Average: Tracks medium-term price trends. Used to identify key support and resistance levels.")
    with col_c3:
        show_anom  = st.checkbox("Anomalies", value=True, key="chk_anom", help="Statistical Outliers: Highlights days where the price fluctuates abnormally (beyond 2 standard deviations from the 20-day SMA).")
    with col_c4:
        show_rsi   = st.checkbox("RSI 14", value=True, key="chk_rsi", help="Relative Strength Index (14 days): Measures price momentum. RSI > 70 indicates Overbought conditions, while RSI < 30 indicates Oversold conditions.")
    with col_c5:
        show_macd  = st.checkbox("MACD", value=True, key="chk_macd", help="Moving Average Convergence Divergence: Trend-following momentum indicator. Green bars represent bullish momentum, red bars represent bearish momentum.")

    # Determine dynamic active rows and heights based on checkboxes
    rows = 2
    row_heights = [0.70, 0.30]  # Base layout
    subplot_titles = ["Price (OHLC + SMA)", "Volume"]
    
    rsi_row = None
    macd_row = None
    
    if show_rsi:
        rows += 1
        rsi_row = rows
        subplot_titles.append("Cutler's RSI 14")
        
    if show_macd:
        rows += 1
        macd_row = rows
        subplot_titles.append("MACD (12, 26, 9)")
        
    # Set heights and height proportions based on active charts
    if rows == 2:
        row_heights = [0.70, 0.30]
        height = 500
    elif rows == 3:
        row_heights = [0.55, 0.20, 0.25]
        height = 680
    elif rows == 4:
        row_heights = [0.45, 0.15, 0.20, 0.20]
        height = 850

    fig = make_subplots(
        rows=rows, cols=1,
        shared_xaxes=True,
        vertical_spacing=0.05 if rows > 2 else 0.08,
        row_heights=row_heights,
        subplot_titles=tuple(subplot_titles)
    )

    color = get_color(selected_symbol)

    # Candlestick (always Row 1)
    fig.add_trace(go.Candlestick(
        x=sym_full['date_key'],
        open=sym_full['open_price'],
        high=sym_full['high_price'],
        low=sym_full['low_price'],
        close=sym_full['close_price'],
        name="OHLC",
        increasing_line_color='#3fb950',
        decreasing_line_color='#f85149',
        increasing_fillcolor='rgba(63,185,80,0.3)',
        decreasing_fillcolor='rgba(248,81,73,0.3)',
    ), row=1, col=1)

    # SMA 5 (Row 1)
    if show_sma5:
        fig.add_trace(go.Scatter(
            x=sym_full['date_key'], y=sym_full['sma_5'],
            name="SMA 5", line=dict(color='#ffa657', width=1.5, dash='dot')
        ), row=1, col=1)

    # SMA 20 (Row 1)
    if show_sma20:
        fig.add_trace(go.Scatter(
            x=sym_full['date_key'], y=sym_full['sma_20'],
            name="SMA 20", line=dict(color='#d2a8ff', width=2)
        ), row=1, col=1)

    # Anomalies (Row 1)
    if show_anom:
        anom_df = sym_full[sym_full['is_anomaly'] == 1]
        high_df = anom_df[anom_df['anomaly_type'] == 'High']
        low_df  = anom_df[anom_df['anomaly_type'] == 'Low']

        if not high_df.empty:
            fig.add_trace(go.Scatter(
                x=high_df['date_key'], y=high_df['close_price'],
                mode='markers', name='⬆ High Anomaly',
                marker=dict(symbol='triangle-up', color='#f85149', size=12, line=dict(color='white', width=1))
            ), row=1, col=1)

        if not low_df.empty:
            fig.add_trace(go.Scatter(
                x=low_df['date_key'], y=low_df['close_price'],
                mode='markers', name='⬇ Low Anomaly',
                marker=dict(symbol='triangle-down', color='#3fb950', size=12, line=dict(color='white', width=1))
            ), row=1, col=1)

    # Volume (always Row 2)
    vol_colors = ['#3fb950' if c >= o else '#f85149'
                  for c, o in zip(sym_full['close_price'], sym_full['open_price'])]
    fig.add_trace(go.Bar(
        x=sym_full['date_key'], y=sym_full['volume'],
        name="Volume", marker_color=vol_colors, opacity=0.7
    ), row=2, col=1)

    # RSI Subplot (Row rsi_row)
    if show_rsi and rsi_row is not None:
        fig.add_trace(go.Scatter(
            x=sym_full['date_key'], y=sym_full['rsi_14'],
            name="RSI 14", line=dict(color='#00d4ff', width=2)
        ), row=rsi_row, col=1)
        
        # Reference zones (70 Overbought, 30 Oversold)
        fig.add_hline(y=70, line_dash="dash", line_color="#f85149", row=rsi_row, col=1, opacity=0.5)
        fig.add_hline(y=30, line_dash="dash", line_color="#3fb950", row=rsi_row, col=1, opacity=0.5)
        fig.update_yaxes(range=[10, 90], row=rsi_row, col=1)

    # MACD Subplot (Row macd_row)
    if show_macd and macd_row is not None:
        fig.add_trace(go.Scatter(
            x=sym_full['date_key'], y=sym_full['macd_line'],
            name="MACD Line", line=dict(color='#e6edf3', width=1.5)
        ), row=macd_row, col=1)
        
        fig.add_trace(go.Scatter(
            x=sym_full['date_key'], y=sym_full['signal_line'],
            name="Signal Line", line=dict(color='#ffa657', width=1.5, dash='dot')
        ), row=macd_row, col=1)
        
        hist_colors = ['#3fb950' if h >= 0 else '#f85149' for h in sym_full['macd_histogram']]
        fig.add_trace(go.Bar(
            x=sym_full['date_key'], y=sym_full['macd_histogram'],
            name="MACD Hist", marker_color=hist_colors, opacity=0.8
        ), row=macd_row, col=1)

    fig.update_layout(
        template="plotly_dark",
        plot_bgcolor='#0d1117',
        paper_bgcolor='#0d1117',
        height=height,
        xaxis_rangeslider_visible=False,
        legend=dict(
            orientation="v",
            yanchor="top",
            y=1,
            xanchor="left",
            x=1.02
        ),
        font=dict(color='#c9d1d9'),
        margin=dict(l=10, r=150, t=50, b=10),
    )
    fig.update_xaxes(gridcolor='#21262d', showgrid=True)
    fig.update_yaxes(gridcolor='#21262d', showgrid=True)

    st.plotly_chart(fig, use_container_width=True)

# ── Tab 2: Anomaly Report ─────────────────────────────────────────────────────
with tab2:
    anom_all = sym_metrics[sym_metrics['is_anomaly'] == 1].copy()

    colA, colB = st.columns(2)
    with colA:
        st.markdown(f"### ⚠️ Anomaly Summary for {selected_symbol}")
        st.markdown(f"- **Total anomalies detected:** {total_anomalies}")
        st.markdown(f"- **Price spike (High):** {high_anom} events")
        st.markdown(f"- **Price crash (Low):**  {low_anom} events")

    with colB:
        if total_anomalies > 0:
            fig_pie = px.pie(
                values=[high_anom, low_anom],
                names=['High Anomaly', 'Low Anomaly'],
                color_discrete_sequence=['#f85149', '#3fb950'],
                hole=0.5
            )
            fig_pie.update_layout(
                paper_bgcolor='#0d1117', plot_bgcolor='#0d1117',
                font=dict(color='#c9d1d9'), height=250,
                showlegend=True, margin=dict(t=20, b=0)
            )
            st.plotly_chart(fig_pie, use_container_width=True)

    if not anom_all.empty:
        st.markdown("### 📋 Anomaly Event Log")
        anom_display = anom_all[['date_key', 'close_price', 'sma_20', 'stddev_20', 'anomaly_type']].copy()
        anom_display['deviation'] = ((anom_display['close_price'] - anom_display['sma_20']) / anom_display['stddev_20']).round(2)
        anom_display.columns = ['Date', 'Close Price', 'SMA 20', 'StdDev (20)', 'Type', 'Deviation (σ)']
        anom_display = anom_display.sort_values('Date', ascending=False)
        st.dataframe(
            anom_display.style.map(
                lambda v: 'color: #f85149; font-weight: bold' if v == 'High' else ('color: #3fb950; font-weight: bold' if v == 'Low' else ''),
                subset=['Type']
            ),
            use_container_width=True, hide_index=True
        )
    else:
        st.info("No anomalies detected in the current dataset.")

# ── Tab 3: Multi-Symbol Comparison ────────────────────────────────────────────
with tab3:
    st.markdown("### 📊 Normalized Performance Comparison (%)")
    st.caption("All prices normalized to 100 at the start of the period for fair comparison.")

    fig_comp = go.Figure()
    for sym in symbols:
        sym_data = df_metrics[df_metrics['symbol'] == sym].sort_values('date_key')
        if sym_data.empty: continue
        base = sym_data['close_price'].iloc[0]
        normalized = (sym_data['close_price'] / base - 1) * 100
        fig_comp.add_trace(go.Scatter(
            x=sym_data['date_key'], y=normalized,
            name=sym, line=dict(color=get_color(sym), width=2)
        ))

    fig_comp.add_hline(y=0, line_dash="dash", line_color="#8b949e", opacity=0.5)
    fig_comp.update_layout(
        template="plotly_dark",
        plot_bgcolor='#0d1117',
        paper_bgcolor='#0d1117',
        height=450,
        yaxis_title="Return (%)",
        legend=dict(
            orientation="v",
            yanchor="top",
            y=1,
            xanchor="left",
            x=1.02
        ),
        font=dict(color='#c9d1d9'),
        margin=dict(l=10, r=150, t=50, b=10),
    )
    fig_comp.update_xaxes(gridcolor='#21262d')
    fig_comp.update_yaxes(gridcolor='#21262d', ticksuffix="%")
    st.plotly_chart(fig_comp, use_container_width=True)

    # Heatmap: Anomaly count per symbol
    st.markdown("### 🗺️ Anomaly Heatmap by Symbol")
    anom_counts = df_metrics[df_metrics['is_anomaly'] == 1].groupby(['symbol', 'anomaly_type']).size().reset_index(name='count')
    if not anom_counts.empty:
        fig_heat = px.bar(
            anom_counts, x='symbol', y='count', color='anomaly_type',
            barmode='group',
            color_discrete_map={'High': '#f85149', 'Low': '#3fb950'},
            labels={'count': 'Anomaly Count', 'symbol': 'Symbol', 'anomaly_type': 'Type'}
        )
        fig_heat.update_layout(
            template="plotly_dark", plot_bgcolor='#0d1117', paper_bgcolor='#0d1117',
            height=300, font=dict(color='#c9d1d9'), margin=dict(l=0, r=0, t=20, b=0)
        )
        st.plotly_chart(fig_heat, use_container_width=True)

# ── Tab 4: Historical Metadata ─────────────────────────────────────────────────
with tab4:
    st.markdown("### 📜 Company Profile History")
    
    if df_stocks is not None and not df_stocks.empty:
        ticker_history = df_stocks[df_stocks['symbol'] == selected_symbol].copy()
        
        # Build visual table
        display_hist = ticker_history[['company_name', 'sector', 'industry', 'dbt_valid_from', 'dbt_valid_to', 'is_current']].copy()
        display_hist['dbt_valid_from'] = pd.to_datetime(display_hist['dbt_valid_from']).dt.strftime('%Y-%m-%d %H:%M:%S')
        
        # Render status
        display_hist['Status'] = display_hist['is_current'].apply(lambda x: "🟢 Active / Current" if x else "🔴 Expired / Historic")
        display_hist['dbt_valid_to'] = display_hist['dbt_valid_to'].apply(lambda x: "Present" if pd.isna(x) or str(x).startswith("NaT") or str(x) == "None" or str(x) == "" else pd.to_datetime(x).strftime('%Y-%m-%d %H:%M:%S'))
        
        display_hist = display_hist.rename(columns={
            'company_name': 'Company Name',
            'sector': 'Sector',
            'industry': 'Industry',
            'dbt_valid_from': 'Valid From',
            'dbt_valid_to': 'Valid To'
        })
        
        display_hist = display_hist[['Company Name', 'Sector', 'Industry', 'Valid From', 'Valid To', 'Status']]
        
        st.dataframe(display_hist, use_container_width=True, hide_index=True)
    else:
        st.warning("No stock metadata found in dim_stocks.")
