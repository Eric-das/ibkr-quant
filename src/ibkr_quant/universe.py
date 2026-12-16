"""策略股票池（config/settings.yaml 的 strategy_universe）：合约、报价单位、换成英镑的收盘价。"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
from ib_async import Stock

from .config import SETTINGS
from .db import read_closes


@dataclass(frozen=True)
class Instrument:
    symbol: str
    currency: str
    exchange: str
    conId: int
    price_scale: float = 1.0      # 报价 × price_scale = 以 currency 主单位计的价格（便士报价是 0.01）
    name: str = ""
    proxy_for: str = ""

    def contract(self) -> Stock:
        return Stock(self.symbol, "SMART", self.currency, conId=self.conId, primaryExchange=self.exchange)


def instruments() -> list[Instrument]:
    return [Instrument(**d) for d in SETTINGS.get("strategy_universe", [])]


def by_symbol() -> dict[str, Instrument]:
    return {i.symbol: i for i in instruments()}


def raw_closes() -> pd.DataFrame:
    """库里的原始收盘价（交易所报价单位）。"""
    return read_closes([i.symbol for i in instruments()])


def closes_base(base: str = "GBP") -> pd.DataFrame:
    """换成账户本位币主单位的收盘价。目前股票池全是英镑计价，只需处理便士报价。"""
    raw = raw_closes()
    out = {}
    for i in instruments():
        if i.currency != base:
            raise NotImplementedError(f"{i.symbol} 以 {i.currency} 计价，还没接汇率换算")
        if i.symbol in raw:
            out[i.symbol] = raw[i.symbol] * i.price_scale
    df = pd.DataFrame(out).dropna(how="all")
    return df.ffill(limit=5)          # 个别标的某天没成交：沿用前一天收盘价


def update(ib, duration: str | None = None) -> dict[str, str]:
    """用已连接的 ib 把股票池日线补进 PostgreSQL。返回 {symbol: 最新日期}。"""
    from .data.fetch import historical_bars
    from .db import init_db, last_ts, upsert_bars

    init_db()
    out = {}
    for inst in instruments():
        dur = duration or ("8 Y" if last_ts(inst.symbol) is None else "3 M")
        df = historical_bars(ib, inst.contract(), duration=dur, bar_size="1 day", what_to_show="TRADES")
        if df.empty:
            out[inst.symbol] = "没有数据"
            continue
        df = df[df["close"] > 0]
        upsert_bars(df, inst.symbol)
        out[inst.symbol] = str(df.index[-1].date())
    return out
