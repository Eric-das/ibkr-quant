"""第 3 步 组合构建：输入信号分数和价格表，输出目标权重（合计 ≤ 1，其余是现金）。
换信号不用改这里；换配仓方法（等权、优化器…）不用改信号。
"""
from __future__ import annotations

import pandas as pd


def inverse_vol_long_only(scores: pd.Series, closes: pd.DataFrame, vol_window: int = 60, cap: float = 0.40,
                          min_score: float = 0.0) -> pd.Series:
    """只持有分数 > min_score 的标的，按近 vol_window 日波动率的倒数分配，单只上限 cap，分不完的留现金。"""
    w = pd.Series(0.0, index=closes.columns)
    if len(closes.dropna(how="all")) <= vol_window:
        return w
    vol = closes.pct_change(fill_method=None).iloc[-vol_window:].std()
    ok = (scores.reindex(closes.columns) > min_score) & (vol > 0)
    if not ok.any():
        return w
    inv = 1 / vol[ok]
    w[ok] = (inv / inv.sum()).clip(upper=cap)
    return w


def equal_weight(scores: pd.Series, closes: pd.DataFrame, cap: float = 1.0) -> pd.Series:
    """所有有分数的标的等权（基准用）。"""
    ok = scores.reindex(closes.columns).notna()
    w = pd.Series(0.0, index=closes.columns)
    if ok.any():
        w[ok] = min(1 / ok.sum(), cap)
    return w
