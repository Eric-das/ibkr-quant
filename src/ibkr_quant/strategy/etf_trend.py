"""ETF 趋势 + 波动率倒数加权（第一个跑通全流程用的简单模型，参数没有调过）。

规则：每个月最后一个交易日，
1. 只保留过去 `lookback` 个交易日收益为正的 ETF（趋势过滤）；
2. 入选的按过去 `vol_window` 日波动率的倒数分配权重；
3. 单只上限 `cap`，分不完的部分留现金。
"""
from __future__ import annotations

import pandas as pd


def target_weights(closes: pd.DataFrame, lookback: int = 126, vol_window: int = 60, cap: float = 0.40) -> pd.Series:
    """用 closes 最后一行之前（含）的数据算目标权重。数据不够时该标的权重为 0。"""
    closes = closes.dropna(how="all")
    w = pd.Series(0.0, index=closes.columns)
    if len(closes) <= max(lookback, vol_window):
        return w
    mom = closes.iloc[-1] / closes.iloc[-1 - lookback] - 1      # 历史不够的标的这里是 NaN，自动不入选
    vol = closes.pct_change(fill_method=None).iloc[-vol_window:].std()
    ok = (mom > 0) & (vol > 0)
    if not ok.any():
        return w
    inv = (1 / vol[ok])
    w[ok] = (inv / inv.sum()).clip(upper=cap)
    return w


def month_end_dates(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    s = pd.Series(index, index=index)
    return pd.DatetimeIndex(s.groupby([index.year, index.month]).last())   # 保留时区
