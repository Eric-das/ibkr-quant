"""模拟盘下单。只连模拟账户：端口必须是 7497（TWS paper）或 4002（Gateway paper），
且账户号必须以 D 开头（IBKR 模拟账户是 DU…/DF…）。任何一条不满足就拒绝，不会碰实盘。

下单一律用限价单：模拟账户没有行情订阅，TWS 不接受市价单（错误 354）。
限价 = 参考价 ×（1 ± buffer），再按交易所的最小价位取整。
"""
from __future__ import annotations

import math
from contextlib import contextmanager
from typing import Iterator

import pandas as pd
from ib_async import IB, LimitOrder

from ..config import IBConn
from ..universe import Instrument
from .plan import plan_orders  # noqa: F401  （回测和下单共用）

PAPER_PORTS = {7497, 4002}


class NotPaperError(RuntimeError):
    pass


def assert_paper(port: int, accounts: list[str]) -> None:
    if port not in PAPER_PORTS:
        raise NotPaperError(f"端口 {port} 不是模拟盘端口 {sorted(PAPER_PORTS)}，拒绝连接")
    if not accounts or not all(a.upper().startswith("D") for a in accounts):
        raise NotPaperError("连接到的账户不是模拟账户（账户号不以 D 开头），拒绝继续")


@contextmanager
def paper_session(port: int = 7497, client_id: int = 21, timeout: float = 10) -> Iterator[IB]:
    """可下单的连接（readonly=False），连上后立刻核对是不是模拟账户。"""
    if port not in PAPER_PORTS:
        raise NotPaperError(f"端口 {port} 不是模拟盘端口 {sorted(PAPER_PORTS)}，拒绝连接")
    ib = IB()
    ib.connect(IBConn().host, port, clientId=client_id, timeout=timeout, readonly=False)
    try:
        assert_paper(port, ib.managedAccounts())
        yield ib
    finally:
        ib.disconnect()


def net_liquidation(ib: IB) -> tuple[float, str]:
    """账户净值和它的币种（账户本位币）。"""
    for v in ib.accountValues():
        if v.tag == "NetLiquidation" and v.currency not in ("", "BASE"):
            return float(v.value), v.currency
    raise RuntimeError("读不到 NetLiquidation")


def current_shares(ib: IB, symbols: list[str]) -> pd.Series:
    pos = {p.contract.symbol: p.position for p in ib.positions() if p.contract.secType == "STK"}
    return pd.Series({s: float(pos.get(s, 0.0)) for s in symbols})


def working_shares(ib: IB, symbols: list[str]) -> pd.Series:
    """还没成交的挂单里的净股数（买为正）。调仓前要算进去，避免重复下单。"""
    out = {s: 0.0 for s in symbols}
    for t in ib.reqAllOpenOrders():
        s = t.contract.symbol
        if s in out and t.orderStatus.status not in ("Cancelled", "Filled", "Inactive"):
            out[s] += (1 if t.order.action == "BUY" else -1) * float(t.orderStatus.remaining or t.order.totalQuantity)
    return pd.Series(out)


def round_to_tick(price: float, tick: float, up: bool) -> float:
    n = price / tick
    n = math.ceil(n - 1e-9) if up else math.floor(n + 1e-9)
    return round(n * tick, 10)


def tick_size(ib: IB, inst: Instrument, price: float) -> float:
    """该价位上的最小报价单位（读交易所的价位表）。"""
    details = ib.reqContractDetails(inst.contract())
    d = next((x for x in details if x.contract.primaryExchange == inst.exchange), details[0])
    exchanges, rules = d.validExchanges.split(","), d.marketRuleIds.split(",")
    rule = rules[exchanges.index(inst.exchange)] if inst.exchange in exchanges else rules[0]
    tick = d.minTick
    for inc in ib.reqMarketRule(int(rule)):
        if price >= inc.lowEdge:
            tick = inc.increment
    return float(tick)


def submit(ib: IB, plan: pd.DataFrame, insts: dict[str, Instrument], buffer_bps: float = 30.0) -> list[dict]:
    """先卖后买，限价单。plan 的 price 是本位币主单位；下单价换回交易所报价单位（便士等）。
    返回每张订单的记录（含 trade 对象，稍后可读最新状态）。"""
    out = []
    for sym, row in plan.sort_values("delta").iterrows():
        qty = int(row["delta"])
        if qty == 0:
            continue
        inst = insts[sym]
        ref = float(row["price"]) / inst.price_scale
        buy = qty > 0
        limit = round_to_tick(ref * (1 + (buffer_bps if buy else -buffer_bps) / 1e4), tick_size(ib, inst, ref), up=buy)
        trade = ib.placeOrder(inst.contract(), LimitOrder("BUY" if buy else "SELL", abs(qty), limit, tif="DAY"))
        out.append({"symbol": sym, "action": trade.order.action, "quantity": abs(qty), "limit_price": limit,
                    "ref_price": ref, "price_scale": inst.price_scale, "trade": trade})
    return out


def collect_fills(ib: IB, symbols: list[str]) -> list[dict]:
    """TWS 里能查到的成交（当天的；所以每天都要同步一次）连同佣金回报。"""
    rows = []
    for f in ib.reqExecutions():
        if f.contract.symbol not in symbols:
            continue
        cr = f.commissionReport
        has_cr = cr is not None and cr.execId
        rows.append({"exec_id": f.execution.execId, "ts": f.execution.time, "account": f.execution.acctNumber,
                     "symbol": f.contract.symbol, "side": f.execution.side, "shares": float(f.execution.shares),
                     "price": float(f.execution.price), "currency": f.contract.currency, "exchange": f.execution.exchange,
                     "order_id": f.execution.orderId, "perm_id": f.execution.permId,
                     "commission": float(cr.commission) if has_cr else None,
                     "commission_currency": cr.currency if has_cr else None})
    return rows
