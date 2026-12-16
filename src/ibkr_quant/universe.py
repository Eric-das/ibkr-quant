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


def _raw_closes() -> pd.DataFrame:
    """内部用：库里的原始收盘价（交易所报价单位，未对齐、未 ffill）。
    不要直接喂给 signals / 策略——各标的交易日历不同会留下 NaN。用 closes_base()。"""
    return read_closes([i.symbol for i in instruments()])


def closes_base(base: str = "GBP", ffill_limit: int | None = None) -> pd.DataFrame:
    """策略唯一的行情入口：换成账户本位币主单位、按统一日历对齐、短缺口前值填充的收盘价。
    目前股票池全是英镑计价，只处理便士报价。ffill_limit 控制某标的停牌/缺数据时最多沿用几天前值，
    默认读 config 的 strategy.ffill_limit（没配就 5）。"""
    if ffill_limit is None:
        ffill_limit = int(SETTINGS.get("strategy", {}).get("ffill_limit", 5))
    raw = _raw_closes()
    missing = [i.symbol for i in instruments() if i.symbol not in raw.columns]
    if missing:
        raise RuntimeError(f"库里没有这些标的的行情：{missing}；先运行 scripts/update_universe.py")
    out = {}
    for i in instruments():
        if i.currency != base:
            raise NotImplementedError(f"{i.symbol} 以 {i.currency} 计价，还没接汇率换算")
        out[i.symbol] = raw[i.symbol] * i.price_scale
    df = pd.DataFrame(out).dropna(how="all")
    return df.ffill(limit=ffill_limit)          # 个别标的某天没成交：沿用前一天收盘价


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
