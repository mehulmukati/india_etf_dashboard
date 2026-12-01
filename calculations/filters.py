"""
Filter module for ETF screening logic including user filters and Top Performer grouping.
"""
import pandas as pd
import numpy as np
from typing import List, Optional, Dict, Tuple
from config import (
    DMA_PERIODS,
    RETURN_PERIODS_DAYS,
    AVERAGE_RETURN_PERIODS,
    MIN_ANNUAL_RETURN_DEFAULT_PCT,
)


def get_available_metric_options() -> List[Dict]:
    """
    Get all available metric options for the main dropdown.
    
    Returns:
        List of dictionaries with 'name' and 'key' for each metric option
    """
    options = []
    
    # Return metrics
    for period_name in RETURN_PERIODS_DAYS.keys():
        options.append({
            'name': f'{period_name}m Return',
            'key': f'{period_name}m_return',
            'group': 'Returns'
        })
    
    # Average return metrics
    for avg_config in AVERAGE_RETURN_PERIODS:
        key = f"avg_{'_'.join([str(p) for p in avg_config['periods']])}m_return"
        name = avg_config['name']
        options.append({
            'name': name,
            'key': key,
            'group': 'Returns'
        })
    
    # Sharpe metrics
    for period_name in RETURN_PERIODS_DAYS.keys():
        options.append({
            'name': f'{period_name}m Sharpe',
            'key': f'{period_name}m_sharpe',
            'group': 'Sharpe'
        })
    
    # Average Sharpe metrics
    for avg_config in AVERAGE_RETURN_PERIODS:
        key = f"avg_{'_'.join([str(p) for p in avg_config['periods']])}m_sharpe"
        name = avg_config['name'].replace('Avg ', 'Avg ') + ' Sharpe'
        options.append({
            'name': name,
            'key': key,
            'group': 'Sharpe'
        })
    
    return options


def calculate_average_metrics(df: pd.DataFrame, metric_type: str = 'return') -> pd.DataFrame:
    """
    Calculate average metrics across multiple periods.

    For metric_type == 'return', the average for each configured group
    (e.g. 3/6/9/12m, 3/6m, 9/12m, 6/9/12m) is the sum of whichever period
    returns are available divided by the FIXED number of periods in that
    group (4, 2, or 3 respectively) - NOT by however many periods happen
    to have data. A period that is unavailable (NaN, typically because the
    ETF doesn't have enough price history) contributes 0 to the sum. A
    group's average is only NaN if every single period in that group is
    unavailable; otherwise it is always divided by the group's fixed size.

    For metric_type == 'sharpe', behavior is unchanged (mean of available
    values, skipping NaNs) - not in scope for this fix.

    Args:
        df: DataFrame with individual period metrics
        metric_type: Either 'return' or 'sharpe'
        
    Returns:
        DataFrame with additional average metric columns
    """
    df = df.copy()
    
    for avg_config in AVERAGE_RETURN_PERIODS:
        periods = avg_config['periods']
        suffix = '_'.join([str(p) for p in periods])

        if metric_type == 'return':
            col_key = f'avg_{suffix}m_return'
            source_cols = [f'{p}m_return' for p in periods]

            # Reindex so a period column that's missing from df entirely
            # is treated as unavailable (NaN) for every row, rather than
            # being silently dropped from both the sum and the divisor.
            sub = df.reindex(columns=source_cols)

            divisor = len(periods)  # ALWAYS the fixed group size (4, 2, or 3)
            all_missing = sub.isna().all(axis=1)
            row_sum = sub.fillna(0).sum(axis=1)

            avg_values = row_sum / divisor
            avg_values[all_missing] = np.nan

            df[col_key] = avg_values
        else:  # sharpe - left untouched, not in scope
            col_key = f'avg_{suffix}m_sharpe'
            source_cols = [f'{p}m_sharpe' for p in periods]

            available_cols = [col for col in source_cols if col in df.columns]
            if available_cols:
                df[col_key] = df[available_cols].mean(axis=1, skipna=True)
    
    return df


def apply_top_performer_filter(
    df: pd.DataFrame,
    metric_column: str,
    prefer_highest_volume: bool = False
) -> pd.DataFrame:
    """
    Apply index-level selection: keep one representative ETF per index_tracked.

    Index ranking is ALWAYS determined by the highest `metric_column` value
    within each `index_tracked` (stored in `_index_rank_score` so downstream
    sorting preserves the index rank order).

    When `prefer_highest_volume` is False, the ETF with the highest
    `metric_column` is displayed for each index.
    When `prefer_highest_volume` is True, the ETF with the highest
    `median_volume` (within the same pre-filtered index group, breaking ties
    by `metric_column`) is displayed while keeping the index's rank intact.

    Args:
        df: DataFrame with pre-filtered ETF data including metrics
        metric_column: Column name to use for ranking indices
        prefer_highest_volume: If True, swap to highest median_volume ETF
            within the same index_tracked while preserving index rank order

    Returns:
        Filtered DataFrame with one ETF per index_tracked and `_index_rank_score`
    """
    if df.empty:
        return df

    if metric_column not in df.columns:
        return df

    # Work on a copy to avoid modifying original
    result = df.copy()

    # Drop rows where index_tracked is missing
    result = result.dropna(subset=['index_tracked'])

    # Keep only rows where the ranking metric is not NaN
    valid = result[result[metric_column].notna()]

    if valid.empty:
        # No valid data -> return empty DataFrame with same columns
        return pd.DataFrame(columns=result.columns)

    # Step 1: Record each index's ranking score (highest selected metric in group)
    index_rank_scores = valid.groupby('index_tracked')[metric_column].max()

    # Step 2: Select representative ETF per index_tracked
    if prefer_highest_volume and 'median_volume' in valid.columns:
        sorted_valid = valid.sort_values(
            by=['median_volume', metric_column],
            ascending=[False, False],
            na_position='last'
        )
        top_performers = (
            sorted_valid.drop_duplicates(subset=['index_tracked'], keep='first')
            .copy()
            .reset_index(drop=True)
        )
    else:
        idx = valid.groupby('index_tracked')[metric_column].idxmax()
        top_performers = result.loc[idx].copy().reset_index(drop=True)

    top_performers['_index_rank_score'] = top_performers['index_tracked'].map(index_rank_scores)
    return top_performers


def apply_dma_filter(
    df: pd.DataFrame,
    above_50_dma: bool = False,
    above_100_dma: bool = False,
    above_200_dma: bool = False
) -> pd.DataFrame:
    """
    Apply DMA filters based on user selections.
    
    Args:
        df: DataFrame with ETF data including DMA columns
        above_50_dma: Whether to filter for price > 50 DMA
        above_100_dma: Whether to filter for price > 100 DMA
        above_200_dma: Whether to filter for price > 200 DMA
        
    Returns:
        Filtered DataFrame
    """
    result = df.copy()
    
    if above_50_dma:
        result = result[result['last_close'] > result['dma_50']]
    
    if above_100_dma:
        result = result[result['last_close'] > result['dma_100']]
    
    if above_200_dma:
        result = result[result['last_close'] > result['dma_200']]
    
    return result


def apply_min_annual_return_filter(
    df: pd.DataFrame,
    min_annual_return: Optional[float],
    apply_filter: bool = True
) -> pd.DataFrame:
    """
    Apply optional minimum 12-month return filter (supports negative thresholds).
    
    Args:
        df: DataFrame with ETF data
        min_annual_return: Minimum 12-month return as decimal (e.g., 0.065 for 6.5%, -0.50 for -50%)
        apply_filter: Whether the minimum annual return filter is enabled
        
    Returns:
        Filtered DataFrame
    """
    if not apply_filter or min_annual_return is None:
        return df
    
    result = df.copy()
    result = result[result['12m_return'] >= min_annual_return]
    
    return result


def apply_category_filter(
    df: pd.DataFrame,
    category: str
) -> pd.DataFrame:
    """
    Apply category filter.
    
    Args:
        df: DataFrame with ETF data including category column
        category: Category selection ('All', 'Broad Based', 'Thematic/Sectoral', 
                  'Foreign', 'All except Foreign')
                  
    Returns:
        Filtered DataFrame
    """
    if category == 'All':
        return df
    
    result = df.copy()
    
    if category == 'Broad Based':
        result = result[result['category'] == 'Broad Based']
    elif category == 'Thematic/Sectoral':
        result = result[result['category'] == 'Thematic/Sectoral']
    elif category == 'Foreign':
        result = result[result['category'] == 'Foreign']
    elif category == 'All except Foreign':
        result = result[result['category'] != 'Foreign']
    
    return result


def apply_min_traded_value_filter(
    df: pd.DataFrame,
    min_traded_value: float
) -> pd.DataFrame:
    """
    Apply minimum average traded value filter using the selected lookback.
    
    Args:
        df: DataFrame with ETF data including avg_turnover column
        min_traded_value: Minimum average turnover (in INR)
        
    Returns:
        Filtered DataFrame
    """
    if min_traded_value is None or min_traded_value == 0:
        return df
    
    result = df.copy()
    result = result[result['avg_turnover'] >= min_traded_value]
    
    return result


def apply_all_filters(
    df: pd.DataFrame,
    selected_metric: str,
    above_50_dma: bool = False,
    above_100_dma: bool = False,
    above_200_dma: bool = False,
    min_annual_return: float = MIN_ANNUAL_RETURN_DEFAULT_PCT / 100,
    category: str = 'All',
    min_traded_value: float = 0,
    apply_min_annual_return: bool = True,
    prefer_highest_volume: bool = False
) -> pd.DataFrame:
    """
    Apply all filters in sequence.
    
    Args:
        df: DataFrame with ETF data and calculated metrics
        selected_metric: Metric column for index ranking
        above_50_dma: Filter for price > 50 DMA
        above_100_dma: Filter for price > 100 DMA
        above_200_dma: Filter for price > 200 DMA
        min_annual_return: Minimum 12-month return (decimal, supports negative values)
        category: Category filter selection
        min_traded_value: Minimum average turnover over the selected lookback
        apply_min_annual_return: Whether to apply the minimum annual return filter
        prefer_highest_volume: Whether to swap to the highest median-volume ETF per index
        
    Returns:
        Fully filtered DataFrame (with `_index_rank_score` attached for sorting)
    """
    result = df.copy()
    
    # Apply DMA filters
    result = apply_dma_filter(result, above_50_dma, above_100_dma, above_200_dma)
    
    # Apply optional minimum annual return filter (prior to ranking)
    result = apply_min_annual_return_filter(
        result,
        min_annual_return,
        apply_filter=apply_min_annual_return
    )
    
    # Apply category filter
    result = apply_category_filter(result, category)
    
    # Apply minimum traded value filter
    if min_traded_value > 0:
        result = apply_min_traded_value_filter(result, min_traded_value)
    
    # Apply index-level selection LAST (after pre-filters narrow down the pool)
    result = apply_top_performer_filter(
        result,
        selected_metric,
        prefer_highest_volume=prefer_highest_volume
    )
    
    return result


def sort_by_selected_metric(
    df: pd.DataFrame,
    metric_column: str,
    ascending: bool = False
) -> pd.DataFrame:
    """
    Sort DataFrame by index rank score (if present) and selected metric.
    Drops internal `_index_rank_score` column after sorting.
    
    Args:
        df: DataFrame to sort
        metric_column: Column to sort by
        ascending: Sort order
        
    Returns:
        Sorted DataFrame
    """
    if df.empty:
        return df.drop(columns=['_index_rank_score'], errors='ignore')
    
    result = df.copy()
    
    if '_index_rank_score' in result.columns:
        result = result.sort_values(
            by=['_index_rank_score', metric_column],
            ascending=[ascending, ascending],
            na_position='last'
        )
        result = result.drop(columns=['_index_rank_score'])
    else:
        result = result.sort_values(
            by=metric_column,
            ascending=ascending,
            na_position='last'
        )
    
    return result.reset_index(drop=True)
