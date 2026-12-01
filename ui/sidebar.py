"""
UI module for building sidebar filter controls.
"""
import streamlit as st
from typing import Dict, List, Tuple
from config import (
    CORRELATION_THRESHOLD_DEFAULT,
    CORRELATION_THRESHOLD_MAX,
    CORRELATION_THRESHOLD_MIN,
    CORRELATION_THRESHOLD_STEP,
    DMA_PERIODS,
    MIN_ANNUAL_RETURN_DEFAULT_PCT,
    MIN_ANNUAL_RETURN_MAX_PCT,
    MIN_ANNUAL_RETURN_MIN_PCT,
    VOLUME_LOOKBACK_DEFAULT_DAYS,
    VOLUME_LOOKBACK_MAX_DAYS,
    VOLUME_LOOKBACK_MIN_DAYS,
)
from calculations.correlation import get_available_correlation_options
from calculations.filters import get_available_metric_options
from calculations.metrics import (
    CALCULATION_METHOD_252_DAYS,
    CALCULATION_METHOD_EXACT_MONTHS,
)


def build_calculation_method_selector() -> str:
    """Build the period calculation methodology selector."""
    return st.radio(
        "Calculation Method",
        options=[CALCULATION_METHOD_252_DAYS, CALCULATION_METHOD_EXACT_MONTHS],
        index=1,
        help=(
            "Choose between the existing 63/126/189/252 trading-day windows "
            "and exact calendar-month windows."
        ),
    )


def build_metric_dropdown() -> str:
    """
    Build the main metric dropdown for sorting/filtering.
    
    Returns:
        Selected metric key
    """
    options = get_available_metric_options()
    
    # Group options by category
    returns_options = [opt for opt in options if opt['group'] == 'Returns']
    sharpe_options = [opt for opt in options if opt['group'] == 'Sharpe']
    
    # Create formatted labels with optgroups using HTML-like structure
    # Streamlit doesn't support true optgroups, so we use separators
    all_labels = []
    all_keys = []
    
    # Returns section
    all_labels.append("--- Returns ---")
    all_keys.append(None)
    
    for opt in returns_options:
        all_labels.append(opt['name'])
        all_keys.append(opt['key'])
    
    # Sharpe section
    all_labels.append("--- Sharpe ---")
    all_keys.append(None)
    
    for opt in sharpe_options:
        all_labels.append(opt['name'])
        all_keys.append(opt['key'])
    
    # Filter out separator entries for actual selection
    selectable_labels = [label for label in all_labels if not label.startswith('---')]
    selectable_keys = [key for key in all_keys if key is not None]
    
    # Find the index of the default metric (Avg 3/6/9/12m Return)
    default_key = 'avg_3_6_9_12m_return'
    default_index = selectable_keys.index(default_key) if default_key in selectable_keys else 0

    selected_label = st.selectbox(
        "Select Metric",
        options=selectable_labels,
        index=default_index,
        help="Choose a metric to rank ETFs. The top performer for each index will be shown."
    )

    # Map label back to key
    selected_index = selectable_labels.index(selected_label)
    selected_key = selectable_keys[selected_index]
    
    return selected_key


def build_risk_free_rate_input() -> float:
    """
    Build risk-free rate input field.
    
    Returns:
        Selected risk-free rate as decimal
    """
    rate_pct = st.number_input(
        "Risk-Free Rate (%)",
        min_value=0.0,
        max_value=50.0,
        value=6.50,
        step=0.25,
        help="Annual risk-free rate used for Sharpe ratio calculation"
    )
    
    return rate_pct / 100


def build_dma_filters() -> Tuple[bool, bool, bool]:
    """
    Build DMA filter checkboxes.
    
    Returns:
        Tuple of (above_50_dma, above_100_dma, above_200_dma)
    """
    st.subheader("DMA Filters")
    
    above_50 = st.checkbox(
        f"Above {DMA_PERIODS[0]} DMA",
        value=False,
        help=f"Show only ETFs trading above their {DMA_PERIODS[0]}-day moving average"
    )
    
    above_100 = st.checkbox(
        f"Above {DMA_PERIODS[1]} DMA",
        value=False,
        help=f"Show only ETFs trading above their {DMA_PERIODS[1]}-day moving average"
    )
    
    above_200 = st.checkbox(
        f"Above {DMA_PERIODS[2]} DMA",
        value=False,
        help=f"Show only ETFs trading above their {DMA_PERIODS[2]}-day moving average"
    )
    
    return above_50, above_100, above_200


def build_category_filter() -> str:
    """
    Build category filter dropdown.
    
    Returns:
        Selected category
    """
    categories = [
        'All',
        'Broad Based',
        'Thematic/Sectoral',
        'Strategy',
        'Foreign',
        'All except Foreign'
    ]
    
    selected = st.selectbox(
        "Category",
        options=categories,
        index=5,
        help="Filter ETFs by category"
    )
    
    return selected


def build_min_annual_return_filter() -> Tuple[bool, float]:
    """
    Build optional minimum annual return filter.

    Unchecked by default so the initial result set matches the previous
    default behavior (when 0.0% skipped filtering). When checked, defaults
    to 6.5% and supports negative thresholds down to -50%.
    
    Returns:
        Tuple of (apply_min_annual_return, min_annual_return_decimal)
    """
    apply_filter = st.checkbox(
        "Filter by Min Annual Return",
        value=False,
        help=(
            "Enable to filter ETFs by minimum 12-month return. Leave unchecked "
            "to include all ETFs regardless of 12-month return (including ETFs "
            "with less than 12 months of history)."
        ),
    )

    if apply_filter:
        min_return_pct = st.number_input(
            "Min Annual Return (%)",
            min_value=MIN_ANNUAL_RETURN_MIN_PCT,
            max_value=MIN_ANNUAL_RETURN_MAX_PCT,
            value=MIN_ANNUAL_RETURN_DEFAULT_PCT,
            step=0.5,
            help="Minimum 12-month return (can be negative, down to -50%)"
        )
    else:
        min_return_pct = MIN_ANNUAL_RETURN_DEFAULT_PCT

    return apply_filter, min_return_pct / 100


def build_volume_lookback_selector() -> int:
    """Build the shared lookback selector for volume and traded value."""
    return st.slider(
        "Volume / Traded Value Lookback (days)",
        min_value=VOLUME_LOOKBACK_MIN_DAYS,
        max_value=VOLUME_LOOKBACK_MAX_DAYS,
        value=VOLUME_LOOKBACK_DEFAULT_DAYS,
        step=1,
        help="Number of recent trading days used for Median Volume and Avg Traded Value"
    )


def build_liquidity_switch() -> bool:
    """Build toggle to switch to the highest median-volume ETF within each index."""
    return st.checkbox(
        "Prefer Highest Volume ETF per Index",
        value=False,
        help=(
            "Keep index rankings based on the selected metric, but display the ETF "
            "with the highest median volume (over the lookback above) within the same index."
        ),
    )


def build_min_traded_value_filter() -> float:
    """
    Build minimum traded value filter.
    
    Returns:
        Minimum average traded value in INR
    """
    min_turnover = st.number_input(
        "Min Avg Traded Value (INR)",
        min_value=0.0,
        value=0.0,
        step=100000.0,
        help="Minimum average daily turnover over the selected lookback period"
    )
    
    return min_turnover


def build_correlation_filter() -> Tuple[bool, str, float]:
    """
    Build correlation filter controls (toggle, period selector, threshold slider).

    Returns:
        Tuple of (remove_correlated_etfs, correlation_period_key, correlation_threshold)
    """
    st.subheader("Correlation Filter")

    remove_correlated = st.checkbox(
        "Remove Highly Correlated ETFs",
        value=False,
        help=(
            "Sequentially drop lower-ranked ETFs whose daily return correlation with "
            "any retained higher-ranked ETF is greater than or equal to the threshold."
        ),
    )

    options = get_available_correlation_options()
    labels = [opt['name'] for opt in options]
    keys = [opt['key'] for opt in options]

    default_key = 'avg_3_6_9_12m_corr'
    default_index = keys.index(default_key) if default_key in keys else 0

    if remove_correlated:
        selected_label = st.selectbox(
            "Correlation Period",
            options=labels,
            index=default_index,
            help=(
                "Lookback window for daily return correlation. Uses the selected "
                "Calculation Method (252 Trading Days or Exact Calendar Months)."
            ),
        )
        selected_key = keys[labels.index(selected_label)]

        threshold = st.slider(
            "Correlation Threshold",
            min_value=CORRELATION_THRESHOLD_MIN,
            max_value=CORRELATION_THRESHOLD_MAX,
            value=CORRELATION_THRESHOLD_DEFAULT,
            step=CORRELATION_THRESHOLD_STEP,
            help="Drop lower-ranked ETFs with correlation >= this threshold",
        )
    else:
        selected_key = keys[default_index]
        threshold = CORRELATION_THRESHOLD_DEFAULT

    return remove_correlated, selected_key, threshold


def build_sidebar() -> Dict:
    """
    Build the complete sidebar with all filters.
    
    Returns:
        Dictionary containing all filter values
    """
    with st.sidebar:
        st.header("Filters")

        # Keep this as the first control in the side panel so the selected
        # methodology is clear before any metric or filter choices.
        calculation_method = build_calculation_method_selector()
        st.divider()
        
        # Main metric dropdown
        selected_metric = build_metric_dropdown()
        
        st.divider()
        
        # Risk-free rate
        risk_free_rate = build_risk_free_rate_input()
        
        st.divider()
        
        # DMA filters
        above_50_dma, above_100_dma, above_200_dma = build_dma_filters()
        
        st.divider()
        
        # Category filter
        category = build_category_filter()
        
        st.divider()
        
        # Optional minimum annual return
        apply_min_annual_return, min_annual_return = build_min_annual_return_filter()

        st.divider()

        # Shared volume and traded-value calculation window + liquidity switch
        volume_lookback_days = build_volume_lookback_selector()
        prefer_highest_volume = build_liquidity_switch()

        st.divider()
        
        # Minimum traded value
        min_traded_value = build_min_traded_value_filter()

        st.divider()

        # Correlation filter
        remove_correlated_etfs, correlation_period, correlation_threshold = build_correlation_filter()
        
        st.divider()
        
        # Table display options
        show_all_columns = st.checkbox(
            "Show All Columns",
            value=False,
            help="If checked, display all available columns. Otherwise, show only default columns plus the selected metric."
        )
        
        return {
            'calculation_method': calculation_method,
            'selected_metric': selected_metric,
            'risk_free_rate': risk_free_rate,
            'min_annual_return': min_annual_return,
            'above_50_dma': above_50_dma,
            'above_100_dma': above_100_dma,
            'above_200_dma': above_200_dma,
            'category': category,
            'apply_min_annual_return': apply_min_annual_return,
            'volume_lookback_days': volume_lookback_days,
            'prefer_highest_volume': prefer_highest_volume,
            'min_traded_value': min_traded_value,
            'remove_correlated_etfs': remove_correlated_etfs,
            'correlation_period': correlation_period,
            'correlation_threshold': correlation_threshold,
            'show_all_columns': show_all_columns
        }
