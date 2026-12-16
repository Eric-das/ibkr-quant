"""ETF 趋势策略 = 信号（signals.trend）+ 组合构建（portfolio.inverse_vol_long_only）。
用来跑通流程的简单模型，参数没有调过。

规则：每个月最后一个交易日，只保留过去 `lookback` 个交易日收益为正的 ETF，
按过去 `vol_window` 日波动率的倒数分配权重，单只上限 `cap`，分不完的留现金。
"""
from __future__ import annotations

import pandas as pd

from .. import portfolio
from . import signals

NAME = "etf_trend"


def target_weights(closes: pd.DataFrame, lookback: int = 126, vol_window: int = 60, cap: float = 0.40) -> pd.Series:
    """= 信号（signals.trend）+ 组合构建（portfolio.inverse_vol_long_only），这里只做编排。
    历史不足由两个子函数各自处理：signals.trend 返回 NaN、portfolio 返回 0。换信号改 signals，换配仓改 portfolio。"""
    return portfolio.inverse_vol_long_only(signals.trend(closes, lookback), closes, vol_window, cap)


def month_end_dates(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    s = pd.Series(index, index=index)
    return pd.DatetimeIndex(s.groupby([index.year, index.month]).last())   # 保留时区


def signal_date_due(index: pd.DatetimeIndex, today: pd.Timestamp) -> pd.Timestamp | None:
    """今天该不该按新信号调仓：库里最后一根日线属于已经过完的月份时，它就是那个月的月末信号日。"""
    last = index[-1]
    today = pd.Timestamp(today)
    if (today.year, today.month) > (last.year, last.month):
        return last
    return None
