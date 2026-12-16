"""按日回测：调仓日收盘算权重，下一个交易日收盘成交，按换手扣成本。"""
from __future__ import annotations

from typing import Callable

import numpy as np
import pandas as pd

from .analysis.returns import TRADING_DAYS


def run(closes: pd.DataFrame, weight_fn: Callable[[pd.DataFrame], pd.Series],
        rebalance_dates: pd.DatetimeIndex, cost_bps: float = 5.0) -> pd.DataFrame:
    """返回 DataFrame：ret（扣成本后的日收益）、turnover、各标的权重。"""
    rets = closes.pct_change().fillna(0.0)
    w = pd.Series(0.0, index=closes.columns)
    pending = None
    rows = []
    rb = set(rebalance_dates)
    for dt in closes.index:
        turnover = 0.0
        if pending is not None:                       # 上一个调仓日算好的权重，今天收盘成交
            turnover = float((pending - w).abs().sum())
            w_new, pending = pending, None
        else:
            w_new = None
        gross = float((w * rets.loc[dt]).sum())       # 今天的收益还是旧持仓的
        port = 1 + gross
        w = w * (1 + rets.loc[dt]) / port if port > 0 else w   # 权重随价格漂移
        if w_new is not None:
            w = w_new
        rows.append({"ts": dt, "ret": gross - turnover * cost_bps / 1e4, "turnover": turnover, **w.to_dict()})
        if dt in rb:
            pending = weight_fn(closes.loc[:dt])
    return pd.DataFrame(rows).set_index("ts")


def stats(ret: pd.Series) -> dict:
    ret = ret.dropna()
    ann = (1 + ret).prod() ** (TRADING_DAYS / len(ret)) - 1
    vol = ret.std() * np.sqrt(TRADING_DAYS)
    nav = (1 + ret).cumprod()
    return {"ann_return": ann, "ann_vol": vol, "sharpe": ann / vol if vol else np.nan,
            "max_drawdown": (nav / nav.cummax() - 1).min()}


def run_shares(closes: pd.DataFrame, weight_fn: Callable[[pd.DataFrame], pd.Series],
               rebalance_dates: pd.DatetimeIndex, capital: float, costs=None,
               min_trade: float = 200.0, cash_buffer: float = 0.01, initial_cost: float = 0.0) -> pd.DataFrame:
    """按股数回测，和模拟盘下单用同一套规则：整股、最小交易额、留现金缓冲、信号次日收盘成交。
    closes、capital、成本都用同一币种（账户本位币）。initial_cost：入金时的一次性成本（如换汇）。
    min_trade、cash_buffer 要和实盘(config.strategy)传一致，两边口径才对齐。

    返回每日 DataFrame：nav、ret、cash、各项成本、n_orders、各标的股数。
    """
    from .costs import ZERO
    from .trading.plan import plan_orders

    costs = costs or ZERO
    cash = capital - initial_cost
    shares = pd.Series(0.0, index=closes.columns)
    pending, rows, prev_nav = None, [], capital
    rb = set(rebalance_dates)
    for i, dt in enumerate(closes.index):
        px = closes.loc[dt]
        c = {"commission": 0.0, "regulatory": 0.0, "slippage": 0.0}
        n_orders = 0
        if pending is not None:
            nav_now = cash + float((shares * px.fillna(0)).sum())
            tradable = px.notna()
            plan = plan_orders(pending[tradable], px[tradable], shares[tradable], nav_now, min_trade, cash_buffer)
            for sym, d in plan["delta"].items():
                if d == 0:
                    continue
                t = costs.trade(d, px[sym])
                cash -= d * px[sym] + sum(t.values())
                shares[sym] += d
                n_orders += 1
                for k in c:
                    c[k] += t[k]
            pending = None
        nav = cash + float((shares * px.fillna(0)).sum())
        rows.append({"ts": dt, "nav": nav, "ret": nav / prev_nav - 1, "cash": cash,
                     "initial": initial_cost if i == 0 else 0.0, **c, "n_orders": n_orders, **shares.to_dict()})
        prev_nav = nav
        if dt in rb:
            pending = weight_fn(closes.loc[:dt])
    return pd.DataFrame(rows).set_index("ts")


def to_base_currency(nav_usd: pd.Series, usd_per_base: pd.Series) -> pd.Series:
    """美元净值折成本位币（如 GBP）。usd_per_base 是 GBPUSD 这样的报价（1 英镑值多少美元）。"""
    fx = usd_per_base.reindex(nav_usd.index).ffill()
    return nav_usd / fx
