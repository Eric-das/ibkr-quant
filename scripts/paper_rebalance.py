"""按 ETF 趋势模型给模拟账户调仓（伦敦上市的英镑 ETF，限价单）。
默认只打印计划，不下单；加 --submit 才下单。只会连模拟盘（端口 7497，账户号 D 开头）。

    python scripts/paper_rebalance.py                  # 只看计划
    python scripts/paper_rebalance.py --capital 50000  # 只用 5 万英镑（默认用账户净值的 --fraction）
    python scripts/paper_rebalance.py --submit         # 在模拟账户下单
"""
import argparse
import sys

from ibkr_quant import universe
from ibkr_quant.config import SETTINGS
from ibkr_quant.strategy.etf_trend import target_weights
from ibkr_quant.trading import paper

ap = argparse.ArgumentParser()
ap.add_argument("--submit", action="store_true", help="真的在模拟账户下单")
ap.add_argument("--port", type=int, default=7497)
ap.add_argument("--capital", type=float, default=None, help="策略用多少本位币资金；不给就用净值 × fraction")
ap.add_argument("--fraction", type=float, default=1.0)
args = ap.parse_args()

insts = universe.by_symbol()
closes = universe.closes_base("GBP")
_cfg = SETTINGS.get("strategy", {}); _mdl = _cfg.get("model", {})
_mkw = dict(lookback=int(_mdl.get("lookback", 126)), vol_window=int(_mdl.get("vol_window", 60)), cap=float(_mdl.get("cap", 0.40)))
weights = target_weights(closes, **_mkw)
print(f"数据截至 {closes.index[-1].date()}；目标权重 {weights.round(3).to_dict()}")

try:
    with paper.paper_session(port=args.port) as ib:
        nlv, ccy = paper.net_liquidation(ib)
        if ccy != "GBP":
            print(f"账户本位币是 {ccy}，脚本目前只支持 GBP"); sys.exit(2)
        capital = args.capital or nlv * args.fraction
        symbols = list(closes.columns)
        held = paper.current_shares(ib, symbols)
        working = paper.working_shares(ib, symbols)
        plan = paper.plan_orders(weights, closes.iloc[-1], held + working, capital, min_trade=float(_cfg.get("min_trade", 200)), cash_buffer=float(_cfg.get("cash_buffer", 0.01)))
        plan.insert(3, "working", working)
        print(f"模拟账户 {ib.managedAccounts()}，净值 {nlv:,.0f} {ccy}，策略资金 {capital:,.0f} {ccy}（held 已含未成交挂单）")
        print(plan.round(2).to_string())
        if not args.submit:
            print("\n只是计划，没有下单。确认后加 --submit。")
            sys.exit(0)
        msgs = []
        ib.errorEvent += lambda reqId, code, msg, contract: msgs.append((code, msg))
        trades = paper.submit(ib, plan, insts)
        ib.sleep(6)
        for t in trades:
            print(t.contract.symbol, t.order.action, t.order.totalQuantity, "限价", t.order.lmtPrice, "→", t.orderStatus.status)
        for code, msg in msgs:
            if code not in (2104, 2106, 2107, 2108, 2158):
                print("  TWS 消息:", code, msg.encode().decode("unicode_escape") if "\\u" in msg else msg)
except paper.NotPaperError as e:
    print("拒绝：", e); sys.exit(2)
except (ConnectionRefusedError, TimeoutError, OSError) as e:
    print(f"连不上 TWS 模拟盘（端口 {args.port}）：{e}\n请先用模拟账户登录 TWS，并确认 API 已启用、端口 7497。")
    sys.exit(2)
