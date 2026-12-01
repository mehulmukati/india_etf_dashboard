"""
Correlation calculation and sequential deduplication module for ETFs.
"""
import numpy as np
import pandas as pd
from typing import Dict, List, Optional, Tuple
from config import (
    CORRELATION_AVERAGE_PERIODS,
    CORRELATION_MIN_OVERLAP_DAYS,
    CORRELATION_PERIODS,
    RETURN_PERIODS_DAYS,
)
from calculations.metrics import (
    CALCULATION_METHOD_252_DAYS,
    CALCULATION_METHOD_EXACT_MONTHS,
    align_prices_to_anchor,
    prepare_price_series,
    resolve_month_anchor,
)


def get_available_correlation_options() -> List[Dict]:
    """
    Build all available correlation period options from config.

    Returns:
        List of dicts with keys 'name', 'key', and 'periods'.
    """
    options = []

    for period in CORRELATION_PERIODS:
        options.append({
            'name': f'{period}M',
            'key': f'{period}m_corr',
            'periods': [period],
        })

    for avg_config in CORRELATION_AVERAGE_PERIODS:
        periods = avg_config['periods']
        suffix = '_'.join(str(p) for p in periods)
        options.append({
            'name': avg_config['name'],
            'key': f'avg_{suffix}m_corr',
            'periods': list(periods),
        })

    return options


def parse_correlation_option(period_key: str) -> List[int]:
    """
    Resolve a correlation option key to its constituent month periods.

    Args:
        period_key: Option key such as '3m_corr' or 'avg_3_6_9_12m_corr'

    Returns:
        List of period lengths in months
    """
    for opt in get_available_correlation_options():
        if opt['key'] == period_key:
            return opt['periods']

    raise ValueError(f"Unknown correlation period key: {period_key}")


def build_daily_returns_matrix(
    ohlc_df: pd.DataFrame,
    nse_codes: List[str],
    anchor_date: pd.Timestamp,
    holidays: Optional[set] = None,
) -> pd.DataFrame:
    """
    Build a date-indexed daily percentage-change matrix strictly for the
    supplied ETFs (already filtered and post-liquidity-switch).

    Each ETF's close price series is aligned to `anchor_date` via
    `align_prices_to_anchor`. Internal missing trading days are forward-filled
    across the union of trading dates without backfilling prior to an ETF's
    first available trade date.

    Args:
        ohlc_df: Raw OHLC DataFrame
        nse_codes: Ordered list of NSE codes to include
        anchor_date: Shared anchor trading date
        holidays: Optional set of NSE holiday date objects

    Returns:
        DataFrame of daily returns (rows = trade dates, columns = nse_codes)
    """
    if ohlc_df.empty or not nse_codes:
        return pd.DataFrame(columns=nse_codes)

    filtered_ohlc = ohlc_df[ohlc_df['nse_code'].isin(nse_codes)]
    if filtered_ohlc.empty:
        return pd.DataFrame(columns=nse_codes)

    aligned_series: Dict[str, pd.Series] = {}
    for code in nse_codes:
        prices = prepare_price_series(filtered_ohlc, code)
        if prices.empty:
            aligned_series[code] = pd.Series(dtype=float)
            continue

        # Collapse any duplicate trade dates by keeping the last close
        prices = prices[~prices.index.duplicated(keep='last')]
        aligned = align_prices_to_anchor(prices, anchor_date, holidays)
        aligned_series[code] = aligned

    price_matrix = pd.DataFrame(aligned_series).sort_index()
    if price_matrix.empty:
        return pd.DataFrame(columns=nse_codes)

    # Forward-fill internal gaps only (do not backfill before listing date)
    price_matrix = price_matrix.ffill()

    # Daily percentage change; keep leading NaNs intact per ETF
    daily_returns = price_matrix.pct_change(fill_method=None)

    # Ensure all requested columns are present in deterministic order
    daily_returns = daily_returns.reindex(columns=nse_codes)
    return daily_returns


def _slice_returns_for_period(
    daily_returns_df: pd.DataFrame,
    months: int,
    calculation_method: str,
    anchor_date: pd.Timestamp,
    holidays: Optional[set] = None,
) -> pd.DataFrame:
    """
    Slice the daily returns matrix for a single lookback window using either
    the 252-trading-day framework or exact calendar months.
    """
    if daily_returns_df.empty:
        return daily_returns_df

    if calculation_method == CALCULATION_METHOD_EXACT_MONTHS:
        start_date = resolve_month_anchor(anchor_date, months, holidays)
        # Daily return on the first trading day strictly after start_date
        # measures the move from start_date's close to that day's close.
        return daily_returns_df.loc[daily_returns_df.index > start_date]

    # 252 Trading Days method (reuses RETURN_PERIODS_DAYS: {3: 63, 6: 126, 9: 189, 12: 252})
    days = RETURN_PERIODS_DAYS[months]
    return daily_returns_df.iloc[-days:]


def _compute_single_period_correlation(
    daily_returns_df: pd.DataFrame,
    months: int,
    calculation_method: str,
    anchor_date: pd.Timestamp,
    holidays: Optional[set] = None,
    min_overlap_days: int = CORRELATION_MIN_OVERLAP_DAYS,
) -> pd.DataFrame:
    """
    Compute the pairwise Pearson correlation matrix for a single period,
    enforcing the 3-month / 63-trading-day minimum overlap floor.
    Pairs below the floor remain NaN here so averages can handle them cleanly.
    """
    cols = list(daily_returns_df.columns)
    if daily_returns_df.empty or not cols:
        return pd.DataFrame(index=cols, columns=cols, dtype=float)

    window_returns = _slice_returns_for_period(
        daily_returns_df,
        months=months,
        calculation_method=calculation_method,
        anchor_date=anchor_date,
        holidays=holidays,
    )

    if window_returns.empty:
        return pd.DataFrame(np.nan, index=cols, columns=cols, dtype=float)

    # Under Exact Months, a 3-calendar-month window may have slightly fewer
    # than 63 trading days (e.g. 59-62) due to NSE holidays. Allow full
    # coverage of that 3M calendar window if it has at least 50 trading days,
    # while preserving the strict 63-day floor for 252-day method & 6/9/12M.
    effective_min_periods = min_overlap_days
    if (
        calculation_method == CALCULATION_METHOD_EXACT_MONTHS
        and months == 3
        and 50 <= len(window_returns) < min_overlap_days
    ):
        effective_min_periods = len(window_returns)

    corr = window_returns.corr(min_periods=effective_min_periods)
    return corr.reindex(index=cols, columns=cols)


def compute_correlation_matrix(
    daily_returns_df: pd.DataFrame,
    period_key: str,
    calculation_method: str = CALCULATION_METHOD_252_DAYS,
    anchor_date: Optional[pd.Timestamp] = None,
    holidays: Optional[set] = None,
    min_overlap_days: int = CORRELATION_MIN_OVERLAP_DAYS,
) -> pd.DataFrame:
    """
    Compute the correlation matrix for a single period or configured average
    of periods (e.g., 3M, 6M, 9M, 12M, Avg 3/6/9/12M).

    Pairs with inadequate overlapping data (below the 3-month / 63-day floor)
    are assigned 0.0 correlation.

    Args:
        daily_returns_df: Daily returns DataFrame (dates x nse_codes)
        period_key: Key from get_available_correlation_options()
        calculation_method: 252 Trading Days or Exact 3/6/9/12 Months
        anchor_date: Shared anchor trading date
        holidays: Set of NSE holiday dates
        min_overlap_days: Minimum overlapping daily return observations

    Returns:
        Square DataFrame of pairwise correlations indexed/columned by nse_code
    """
    cols = list(daily_returns_df.columns)
    if not cols:
        return pd.DataFrame(dtype=float)

    if anchor_date is None and not daily_returns_df.empty:
        anchor_date = pd.Timestamp(daily_returns_df.index[-1]).normalize()

    periods = parse_correlation_option(period_key)

    period_matrices = [
        _compute_single_period_correlation(
            daily_returns_df=daily_returns_df,
            months=m,
            calculation_method=calculation_method,
            anchor_date=anchor_date,
            holidays=holidays,
            min_overlap_days=min_overlap_days,
        )
        for m in periods
    ]

    if len(period_matrices) == 1:
        combined = period_matrices[0].copy()
    else:
        stacked = np.stack([mat.to_numpy(dtype=float) for mat in period_matrices], axis=0)
        with np.errstate(invalid='ignore'):
            # Average over available (non-NaN) period correlations; pairs that
            # fail the floor in all periods remain NaN and are filled with 0.0.
            valid_counts = np.sum(~np.isnan(stacked), axis=0)
            summed = np.nansum(stacked, axis=0)
            mean_arr = np.where(valid_counts > 0, summed / np.where(valid_counts > 0, valid_counts, 1), np.nan)
        combined = pd.DataFrame(mean_arr, index=cols, columns=cols)

    # Inadequate data -> 0.0 correlation; self-correlation -> 1.0
    # Copy to a writable NumPy array for pandas 3.0 Copy-on-Write compatibility.
    arr = combined.fillna(0.0).to_numpy(dtype=float, copy=True)
    np.fill_diagonal(arr, 1.0)
    return pd.DataFrame(arr, index=cols, columns=cols)


def filter_correlated_etfs(
    ranked_df: pd.DataFrame,
    corr_matrix: pd.DataFrame,
    threshold: float,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Sequentially remove lower-ranked ETFs whose correlation with any retained
    higher-ranked ETF is >= threshold.

    Rank 1 is always retained. Rank k is checked only against retained ETFs
    from Ranks 1..(k-1). If one or more retained higher-ranked ETFs have
    correlation >= threshold, the lower-ranked ETF is dropped and all matching
    retained ETFs (with their correlation factors) are recorded.

    Args:
        ranked_df: DataFrame already sorted in rank order (Rank 1 first)
        corr_matrix: Pairwise correlation matrix indexed/columned by nse_code
        threshold: Correlation cutoff (drop if correlation >= threshold)

    Returns:
        Tuple of (retained_df, removed_etfs_df)
    """
    empty_removed = pd.DataFrame(columns=['etf_dropped', 'nse_code', 'correlated_etfs'])
    if ranked_df.empty or corr_matrix.empty:
        return ranked_df.reset_index(drop=True), empty_removed

    retained_indices: List[int] = []
    retained_meta: List[Tuple[str, str]] = []  # (nse_code, display_name)
    removed_records: List[Dict] = []

    for idx, row in ranked_df.iterrows():
        code = row['nse_code']
        etf_name = row.get('scheme_name') or code

        matches: List[Tuple[str, float]] = []
        if code in corr_matrix.index:
            for kept_code, kept_name in retained_meta:
                if kept_code in corr_matrix.columns:
                    corr_val = float(corr_matrix.at[code, kept_code])
                    if not np.isnan(corr_val) and corr_val >= threshold:
                        matches.append((kept_name, corr_val))

        if matches:
            correlated_str = ", ".join(f"{name} ({val:.2f})" for name, val in matches)
            removed_records.append({
                'etf_dropped': etf_name,
                'nse_code': code,
                'correlated_etfs': correlated_str,
            })
        else:
            retained_indices.append(idx)
            retained_meta.append((code, etf_name))

    retained_df = ranked_df.loc[retained_indices].reset_index(drop=True)
    removed_df = (
        pd.DataFrame(removed_records)
        if removed_records
        else empty_removed
    )
    return retained_df, removed_df
