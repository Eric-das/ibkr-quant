"""每天跑一次的主流程（模拟盘）。六步依次执行，任何一步出问题就停在那一步：

  1 数据      更新股票池日线
  6 记账      同步成交回报、给账户拍快照（先记账，再决定今天做什么）
  2 信号 + 3 组合   月末信号日算新的目标权重，存进 targets 表
  4 风控      下单前检查，不过就不下单
  5 执行      目标 − 当前持仓（含挂单）= 订单；限价单

默认只打印计划；加 --submit 才下单。只连模拟盘（端口 7497，账户号 D 开头）。

    python scripts/run_daily.py              # 看今天会做什么
    python scripts/run_daily.py --submit     # 真的在模拟账户下单
    python scripts/run_daily.py --init       # 第一次：不等月末，直接按最新数据建立目标
"""
import argparse
import logging
import sys

import pandas as pd

from ibkr_quant import ledger, risk, universe
from ibkr_quant.config import DATA_DIR, SETTINGS
from ibkr_quant.strategy import etf_trend
from ibkr_quant.trading import paper

ap = argparse.ArgumentParser()
ap.add_argument("--submit", action="store_true")
ap.add_argument("--init", action="store_true", help="没有未完成目标时，按最新数据立刻建立一个")
ap.add_argument("--no-update", action="store_true", help="跳过数据更新（调试用）")
ap.add_argument("--port", type=int, default=7497)
args = ap.parse_args()

(DATA_DIR / "logs").mkdir(parents=True, exist_ok=True)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%Y-%m-%d %H:%M:%S",
                    handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(DATA_DIR / "logs" / "run_daily.log")])
log = logging.getLogger("run_daily").info
logging.getLogger("ib_async").setLevel(logging.WARNING)

cfg = SETTINGS.get("strategy", {})
capital = float(cfg.get("capital", 50_000))
mdl = cfg.get("model", {})
mkw = dict(lookback=int(mdl.get("lookback", 126)), vol_window=int(mdl.get("vol_window", 60)), cap=float(mdl.get("cap", 0.40)))
min_trade = float(cfg.get("min_trade", 200)); cash_buffer = float(cfg.get("cash_buffer", 0.01))
insts = universe.by_symbol()
symbols = list(insts)
today = pd.Timestamp.now(tz="UTC")
ledger.init()

try:
    with paper.paper_session(port=args.port, client_id=21) as ib:
        account = ib.managedAccounts()[0]
        # 1 数据
        if not args.no_update:
            log(f"[1 数据] {universe.update(ib)}")
        closes = universe.closes_base("GBP")
        # 6 记账（先同步昨天以来的成交）
        new_fills = ledger.record_fills(paper.collect_fills(ib, symbols))
        nlv, ccy = paper.net_liquidation(ib)
        held = paper.current_shares(ib, symbols)
        working = paper.working_shares(ib, symbols)
        ledger.record_snapshot(account, nlv, ccy, {k: v for k, v in held.items() if v})
        log(f"[6 记账] 新成交 {new_fills} 笔；账户净值 {nlv:,.0f} {ccy}；持仓 { {k: v for k, v in held.items() if v} }；挂单 { {k: v for k, v in working.items() if v} }")
        if ccy != "GBP":
            log("账户本位币不是 GBP，停止"); sys.exit(2)

        # 2 信号 + 3 组合：需要新目标吗？
        target = ledger.latest_target()
        due = etf_trend.signal_date_due(closes.index, today)
        if due is not None and (target is None or pd.Timestamp(target["asof"]) < due.tz_localize(None).normalize()):
            w = etf_trend.target_weights(closes, **mkw)
            tid = ledger.save_target(due, capital, w, note="月末信号")
            log(f"[2-3 信号/组合] 新目标（信号日 {due.date()}）：{w.round(3).to_dict()}")
            target = ledger.latest_target()
        elif target is None and args.init:
            w = etf_trend.target_weights(closes, **mkw)
            ledger.save_target(closes.index[-1], capital, w, note="初始化")
            log(f"[2-3 信号/组合] 初始化目标（数据截至 {closes.index[-1].date()}）：{w.round(3).to_dict()}")
            target = ledger.latest_target()
        if target is None:
            log("[2-3 信号/组合] 还没有目标，也没到月末信号日；今天不交易（第一次可加 --init）"); sys.exit(0)
        if target["status"] != "open":
            log(f"[2-3 信号/组合] 最近的目标（信号日 {target['asof']}）已{ {'done': '完成', 'expired': '过期'}.get(target['status'], target['status']) }；今天不交易"); sys.exit(0)
        age = (today.tz_localize(None).normalize() - pd.Timestamp(target["created_at"]).tz_localize(None).normalize()).days
        if age > int(cfg.get("target_valid_days", 5)):
            ledger.set_target_status(target["id"], "expired", f"{age} 天仍未完成")
            log(f"[5 执行] 目标已挂 {age} 天仍未完成，放弃，等下一个信号日"); sys.exit(0)

        # 5 执行（先出计划）
        weights = pd.Series(target["weights"]).reindex(symbols).fillna(0.0)
        plan = paper.plan_orders(weights, closes.iloc[-1], held + working, float(target["capital"]), min_trade=min_trade, cash_buffer=cash_buffer)
        plan.insert(3, "working", working)
        log(f"[5 执行] 目标（信号日 {target['asof']}，资金 {target['capital']:,.0f}）对应的计划：\n{plan.round(2).to_string()}")
        if (plan["delta"] == 0).all():
            if (working == 0).all():
                ledger.set_target_status(target["id"], "done")
                log("[5 执行] 持仓已和目标一致，目标标记为完成")
            else:
                log("[5 执行] 还有挂单没成交，等它们成交或收盘自动撤销")
            sys.exit(0)

        # 4 风控
        problems = risk.pre_trade_checks(closes, weights, plan, float(target["capital"]), today)
        if problems:
            log("[4 风控] 不下单：\n  - " + "\n  - ".join(problems)); sys.exit(3)
        log("[4 风控] 通过")
        if not args.submit:
            log("只是计划，没有下单。加 --submit 才下单。"); sys.exit(0)

        msgs = []
        ib.errorEvent += lambda reqId, code, msg, contract: msgs.append((reqId, code, msg))
        placed = paper.submit(ib, plan, insts, float(cfg.get("limit_buffer_bps", 30)))
        ib.sleep(6)
        rows = []
        for o in placed:
            t = o.pop("trade")
            err = "; ".join(m for rid, code, m in msgs if rid == t.order.orderId)
            rows.append({**o, "target_id": target["id"], "account": account, "order_id": t.order.orderId,
                         "perm_id": t.order.permId or None, "status": t.orderStatus.status, "message": err or None})
            log(f"[5 执行] {o['symbol']} {o['action']} {o['quantity']} 限价 {o['limit_price']} → {t.orderStatus.status} {err}")
        ledger.record_orders(rows)
        ledger.record_fills(paper.collect_fills(ib, symbols))
except paper.NotPaperError as e:
    log(f"拒绝：{e}"); sys.exit(2)
except (ConnectionRefusedError, TimeoutError, OSError) as e:
    log(f"连不上 TWS 模拟盘（端口 {args.port}）：{e}"); sys.exit(2)
