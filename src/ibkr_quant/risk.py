"""下单前检查（第 5 步）。任何一条不过就不下单。参数在 config/settings.yaml 的 risk 段。
另有总开关：项目根目录下存在 HALT 文件时，一律不下单。
"""
from __future__ import annotations

import pandas as pd

from .config import PROJECT_ROOT, SETTINGS

HALT_FILE = PROJECT_ROOT / "HALT"


def pre_trade_checks(closes: pd.DataFrame, weights: pd.Series, plan: pd.DataFrame, capital: float,
                     today: pd.Timestamp | None = None) -> list[str]:
    """返回问题列表；空列表表示可以下单。"""
    cfg = SETTINGS.get("risk", {})
    today = (today or pd.Timestamp.now(tz="UTC")).tz_convert("UTC") if (today is None or today.tzinfo) else today.tz_localize("UTC")
    problems = []
    if HALT_FILE.exists():
        problems.append(f"总开关：存在 {HALT_FILE.name} 文件")
    age = (today.normalize() - closes.index[-1].normalize()).days
    if age > cfg.get("max_data_age_days", 4):
        problems.append(f"数据过期：最新日线 {closes.index[-1].date()}，距今 {age} 天")
    last = closes.iloc[-1]
    if last.isna().any():
        problems.append(f"最新一天缺价格：{list(last[last.isna()].index)}")
    move = closes.pct_change(fill_method=None).iloc[-1].abs()
    big = move[move > cfg.get("max_daily_move", 0.15)]
    if len(big):
        problems.append(f"价格异常跳变：{big.round(3).to_dict()}")
    if (weights < -1e-9).any() or weights.sum() > 1 + 1e-6:
        problems.append(f"目标权重不合法：合计 {weights.sum():.3f}")
    if weights.max() > cfg.get("max_weight", 0.45) + 1e-9:
        problems.append(f"单只目标仓位 {weights.max():.2f} 超过上限 {cfg.get('max_weight', 0.45)}")
    trades = plan[plan["delta"] != 0]
    if len(trades) > cfg.get("max_orders", 10):
        problems.append(f"订单数 {len(trades)} 超过上限")
    buys = (trades["delta"].clip(lower=0) * trades["price"]).sum()
    if buys > capital * 1.01:
        problems.append(f"买入总额 {buys:,.0f} 超过策略资金 {capital:,.0f}")
    target_value = (plan["target"] * plan["price"]).sum()
    if target_value > capital * 1.01:
        problems.append(f"目标持仓市值 {target_value:,.0f} 超过策略资金 {capital:,.0f}")
    return problems
