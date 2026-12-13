"""目标权重 → 订单计划。回测和模拟盘共用这一个函数，保证两边规则一致。"""
from __future__ import annotations

import math

import pandas as pd


def plan_orders(weights: pd.Series, prices: pd.Series, held: pd.Series, capital: float,
                min_trade: float = 200.0, cash_buffer: float = 0.01) -> pd.DataFrame:
    """整股（向下取整）；金额小于 min_trade 的调整跳过（价格、资金、金额同一币种）；留 cash_buffer 比例的现金付佣金和滑点。"""
    investable = capital * (1 - cash_buffer)
    target = (weights * investable / prices).apply(lambda x: math.floor(x) if x == x else 0)
    df = pd.DataFrame({"weight": weights, "price": prices, "held": held, "target": target})
    df["delta"] = df["target"] - df["held"]
    df["value"] = df["delta"] * df["price"]
    df.loc[df["value"].abs() < min_trade, "delta"] = 0
    return df
