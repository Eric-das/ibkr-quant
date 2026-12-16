"""第 2 步 信号：输入价格表，输出每只标的一个分数（越大越看好；NaN = 没有观点）。
信号只管"看好谁"，不管买多少——仓位由 portfolio.py 决定。新信号加在这里，接口保持不变。
"""
from __future__ import annotations

import pandas as pd


def trend(closes: pd.DataFrame, lookback: int = 126) -> pd.Series:
    """过去 lookback 个交易日的收益。历史不够的标的返回 NaN。
    先 ffill 一次做防御:即使调用方传的是未对齐的行情(个别标的尾部缺一两天),
    也不会因对齐产生的 NaN 而把整只标的算成无观点。标准入口是 universe.closes_base()。"""
    closes = closes.dropna(how="all").ffill(limit=5)
    if len(closes) <= lookback:
        return pd.Series(float("nan"), index=closes.columns)
    return closes.iloc[-1] / closes.iloc[-1 - lookback] - 1
