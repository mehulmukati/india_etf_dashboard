"""
Service layer for orchestrating data processing pipeline.
Keeps app.py lean by encapsulating the main workflow logic.
"""
import pandas as pd
from typing import Dict, Optional, Tuple
from database.fetch_data import (
    fetch_etf_master,
    fetch_etf_nav,
    fetch_etf_ohlc,
    get_last_trading_date,
    get_nse_holidays,
)
from calculations.metrics import calculate_all_metrics_for_etf
from calculations.filters import apply_all_filters, sort_by_selected_metric, calculate_average_metrics
from calculations.correlation import (
    build_daily_returns_matrix,
    compute_correlation_matrix,
    filter_correlated_etfs,
)
from config import (
    CORRELATION_THRESHOLD_DEFAULT,
    NSE_HOLIDAYS_SEGMENT,
)


def load_all_data():
    """
    Load all required data from the database.
    
    Returns:
        Tuple of (master_df, nav_df, ohlc_df)
    """
    master_df = fetch_etf_master()
    nav_df = fetch_etf_nav()
    ohlc_df = fetch_etf_ohlc()
    return master_df, nav_df, ohlc_df


def resolve_anchor_and_holidays(ohlc_df: pd.DataFrame) -> Tuple[pd.Timestamp, set]:
    """
    Derive the shared anchor trading date from the OHLC DataFrame and load
    NSE holidays once so metrics and correlations use the exact same date grid.
    """
    if ohlc_df.empty or "trade_date" not in ohlc_df.columns:
        data_max_date = None
    else:
        max_ts = pd.to_datetime(ohlc_df["trade_date"]).max()
        data_max_date = max_ts.date() if pd.notna(max_ts) else None

    anchor_date = pd.Timestamp(
        get_last_trading_date(NSE_HOLIDAYS_SEGMENT, start_date=data_max_date)
    )
    holidays = get_nse_holidays(NSE_HOLIDAYS_SEGMENT)
    return anchor_date, holidays


def calculate_all_etf_metrics(
    master_df: pd.DataFrame,
    nav_df: pd.DataFrame,
    ohlc_df: pd.DataFrame,
    risk_free_rate: float,
    calculation_method: str,
    volume_lookback_days: int
) -> pd.DataFrame:
    """
    Calculate metrics for all ETFs in the master list.

    All ETFs are aligned to a single shared anchor date (the last trading
    date derived from the calendar + NSE holiday list) before any metric is
    computed, so every momentum window across every ETF ends on the same day.
    An ETF whose feed is too stale to align within the backfill caps is
    excluded with a visible warning rather than being measured as-of a
    different date.

    Args:
        master_df: ETF master data
        nav_df: NAV data
        ohlc_df: OHLC data
        risk_free_rate: Risk-free rate for Sharpe calculation
        calculation_method: Period lookback methodology selected by the user
        volume_lookback_days: Window (in rows) for volume/turnover stats
        
    Returns:
        DataFrame with all calculated metrics
    """
    anchor_date, holidays = resolve_anchor_and_holidays(ohlc_df)

    metrics_list = []
    stale_etfs = []

    for _, row in master_df.iterrows():
        nse_code = row['nse_code']
        scheme_code = row['scheme_code']
        metrics = calculate_all_metrics_for_etf(
            nse_code=nse_code,
            scheme_code=scheme_code,
            ohlc_df=ohlc_df,
            nav_df=nav_df,
            risk_free_rate=risk_free_rate,
            calculation_method=calculation_method,
            volume_lookback_days=volume_lookback_days,
            anchor_date=anchor_date,
            holidays=holidays
        )

        if metrics:
            # ETF could not be aligned to the shared anchor (stale/delisted
            # price feed): keep it out of the rankings, but report it
            # instead of silently dropping it.
            if pd.isna(metrics.get('close_date', pd.NaT)):
                stale_etfs.append(nse_code)
                continue
            metrics['scheme_name'] = row.get('scheme_name', '')
            metrics['index_tracked'] = row.get('index_tracked', '')
            metrics['category'] = row.get('category', '')
            metrics_list.append(metrics)

    if stale_etfs:
        import streamlit as st
        st.warning(
            f"{len(stale_etfs)} ETF(s) had no price data near the anchor date "
            f"({anchor_date.date()}) and were excluded: {', '.join(sorted(stale_etfs))}"
        )

    if not metrics_list:
        return pd.DataFrame()
    
    results_df = pd.DataFrame(metrics_list)
    results_df = calculate_average_metrics(results_df, 'return')
    results_df = calculate_average_metrics(results_df, 'sharpe')
    
    return results_df


def process_screener(
    results_df: pd.DataFrame,
    filters: Dict,
    ohlc_df: Optional[pd.DataFrame] = None
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Apply all filters, index ranking, optional liquidity switch, and optional
    correlation-based pruning in sequence.

    Sequence:
        1. Pre-filters (DMA, optional min_annual_return, category, min_traded_value)
        2. Rank indices by selected_metric; optionally switch each index to its
           highest median-volume ETF while keeping index rank order unchanged
        3. If correlation pruning is enabled, compute correlation matrix strictly
           on the surviving ETFs and drop lower-ranked ETFs with correlation >= threshold

    Args:
        results_df: DataFrame with calculated metrics
        filters: Dictionary of filter values from sidebar
        ohlc_df: Raw OHLC DataFrame (used only when correlation filtering is enabled)
        
    Returns:
        Tuple of (final_sorted_df, removed_etfs_df)
    """
    empty_removed = pd.DataFrame(columns=['etf_dropped', 'nse_code', 'correlated_etfs'])

    filtered_df = apply_all_filters(
        df=results_df,
        selected_metric=filters['selected_metric'],
        above_50_dma=filters['above_50_dma'],
        above_100_dma=filters['above_100_dma'],
        above_200_dma=filters['above_200_dma'],
        min_annual_return=filters['min_annual_return'],
        category=filters['category'],
        min_traded_value=filters['min_traded_value'],
        apply_min_annual_return=filters.get('apply_min_annual_return', True),
        prefer_highest_volume=filters.get('prefer_highest_volume', False),
    )
    
    sorted_df = sort_by_selected_metric(filtered_df, filters['selected_metric'])

    if (
        filters.get('remove_correlated_etfs', False)
        and ohlc_df is not None
        and not ohlc_df.empty
        and len(sorted_df) > 1
    ):
        anchor_date, holidays = resolve_anchor_and_holidays(ohlc_df)
        daily_returns_df = build_daily_returns_matrix(
            ohlc_df=ohlc_df,
            nse_codes=sorted_df['nse_code'].tolist(),
            anchor_date=anchor_date,
            holidays=holidays,
        )
        corr_matrix = compute_correlation_matrix(
            daily_returns_df=daily_returns_df,
            period_key=filters.get('correlation_period', 'avg_3_6_9_12m_corr'),
            calculation_method=filters['calculation_method'],
            anchor_date=anchor_date,
            holidays=holidays,
        )
        deduped_df, removed_etfs_df = filter_correlated_etfs(
            ranked_df=sorted_df,
            corr_matrix=corr_matrix,
            threshold=filters.get('correlation_threshold', CORRELATION_THRESHOLD_DEFAULT),
        )
        return deduped_df, removed_etfs_df

    return sorted_df, empty_removed
