"""交易成本模型。数字是 IBKR 公开费率表的近似，实际以成交回报为准。
参数的唯一入口是 config/settings.yaml 的 costs 块（见 configured()）：回测和复盘都从那里取，
校准时改配置一处即可，两边同步。注意 IBKR 模拟盘佣金回传为 0，校准佣金要等真实账户成交或月结单。

每笔成交的成本 = 佣金 + 监管费（只有美股卖出）+ 滑点。
- 佣金 = max(每股费 × 股数, 比例 × 成交额)，再夹在 [最低, 成交额 × 上限比例] 之间。
- 滑点：限价单贴着最新价挂，大约付半个买卖价差。

预设：
- US：美股 / 美国 ETF。每股 0.005 美元，每单最低 1 美元，最高成交额的 1%；大盘 ETF 滑点约 1 bp。
- LSE：伦敦上市的英镑 ETF。成交额的 0.05%，每单最低 1 英镑（IBKR 阶梯定价；固定定价是最低 3 英镑，
  阶梯定价另有很小的交易所和清算费，这里没单列）；ETF 不收印花税；
  UCITS ETF 的价差比美国的宽，滑点先按 3 bp。
- 换汇只在"本位币 ≠ 标的币种"时发生：佣金 0.2 bp、每单最低 2 美元，另加约 0.5 bp 价差。
  现在的股票池全是英镑计价，账户本位币也是英镑，所以没有换汇成本；
  标的里含的美元资产的汇率波动已经体现在英镑价格里。
"""
from __future__ import annotations

from dataclasses import dataclass, fields

from .config import SETTINGS


@dataclass(frozen=True)
class Costs:
    commission_per_share: float = 0.0
    commission_pct: float = 0.0
    commission_min: float = 0.0
    commission_max_pct: float = 1.0
    sell_fee_pct: float = 0.0            # 卖出按成交额收的监管费
    sell_fee_per_share: float = 0.0
    sell_fee_per_share_max: float = 0.0
    slippage_bps: float = 0.0
    fx_commission_bps: float = 0.2
    fx_commission_min: float = 2.0
    fx_spread_bps: float = 0.5

    def trade(self, shares: float, price: float) -> dict:
        """一笔成交的各项成本（和 price 同币种）。shares > 0 买，< 0 卖。"""
        n, value = abs(shares), abs(shares) * price
        if n == 0:
            return {"commission": 0.0, "regulatory": 0.0, "slippage": 0.0}
        commission = max(n * self.commission_per_share, value * self.commission_pct, self.commission_min)
        commission = min(commission, value * self.commission_max_pct)
        regulatory = 0.0
        if shares < 0:
            regulatory = value * self.sell_fee_pct + min(n * self.sell_fee_per_share, self.sell_fee_per_share_max)
        return {"commission": commission, "regulatory": regulatory, "slippage": value * self.slippage_bps / 1e4}

    def fx_conversion(self, amount: float) -> float:
        """换汇一次的成本（金额按美元计）。"""
        return max(amount * self.fx_commission_bps / 1e4, self.fx_commission_min) + amount * self.fx_spread_bps / 1e4


# 代码内的兜底值（config 缺失时用）。配置在 config/settings.yaml 的 costs 块，是校准的唯一入口。
_FALLBACK = {
    "us": dict(commission_per_share=0.005, commission_min=1.0, commission_max_pct=0.01,
               sell_fee_pct=27.8e-6, sell_fee_per_share=0.000166, sell_fee_per_share_max=8.30, slippage_bps=1.0),
    "lse": dict(commission_pct=0.0005, commission_min=1.0, slippage_bps=3.0),   # 最低 £1（阶梯定价；用户 2026-12-13 定）
}


def configured(name: str) -> Costs:
    """按名字（lse / us）建成本模型：先取代码兜底值，再用 config 的 costs.<name> 覆盖。"""
    valid = {f.name for f in fields(Costs)}
    params = dict(_FALLBACK.get(name, {}))
    params.update(SETTINGS.get("costs", {}).get(name, {}))
    bad = set(params) - valid
    if bad:
        raise ValueError(f"costs.{name} 里有 Costs 不认识的字段：{sorted(bad)}")
    return Costs(**params)


US = configured("us")
LSE = configured("lse")
ZERO = Costs()
