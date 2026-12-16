"""第 7 步 复盘：读流水账，回答三个问题。
  1. 发了哪些单，成交了多少？
  2. 真实成本（佣金、相对参考价的滑点）和回测假设差多少？
  3. 策略的真实净值和"按同样目标、用回测规则"算出来的净值差多少？
    python scripts/paper_report.py
"""
import pandas as pd

from ibkr_quant import ledger, universe
from ibkr_quant.config import SETTINGS
from ibkr_quant.costs import LSE

ledger.init()
targets, orders, fills, snaps = (ledger.read(t) for t in ("targets", "orders", "fills", "snapshots"))
insts = universe.by_symbol()
pd.set_option("display.width", 220)

print(f"目标 {len(targets)} 个，订单 {len(orders)} 张，成交 {len(fills)} 笔，账户快照 {len(snaps)} 次")
if len(targets):
    print("\n== 调仓目标 ==")
    print(targets[["id", "asof", "capital", "status", "weights", "note"]].tail(6).to_string(index=False))
if len(orders):
    print("\n== 最近的订单 ==")
    print(orders[["ts", "symbol", "action", "quantity", "limit_price", "ref_price", "status", "message"]].tail(10).to_string(index=False))
if not len(fills):
    print("\n还没有成交，成本和净值的对比要等第一次成交之后。")
    raise SystemExit(0)

f = fills.copy()
f["scale"] = f["symbol"].map(lambda s: insts[s].price_scale if s in insts else 1.0)
f["sign"] = f["side"].map({"BOT": 1, "SLD": -1})
f["value"] = f["shares"] * f["price"] * f["scale"]
ref = orders.dropna(subset=["perm_id"]).drop_duplicates("perm_id").set_index("perm_id")["ref_price"]
f["ref_price"] = f["perm_id"].map(ref)
f["slippage_bps"] = f["sign"] * (f["price"] / f["ref_price"] - 1) * 1e4
f["model_commission"] = [LSE.trade(sh * sg, px * sc)["commission"] for sh, sg, px, sc in zip(f["shares"], f["sign"], f["price"], f["scale"])]
print("\n== 成交 ==")
print("（model_commission 和下面的“回测假设”都取自 config 的 costs.lse，与 backtest 同一套口径；校准改那里）")
print(f[["ts", "symbol", "side", "shares", "price", "value", "commission", "model_commission", "slippage_bps"]].round(3).to_string(index=False))
tot = f["value"].sum()
print(f"\n成交额 £{tot:,.0f}；真实佣金 £{f['commission'].sum():,.2f}（{f['commission'].sum() / tot * 1e4:.1f} bp），"
      f"回测假设 £{f['model_commission'].sum():,.2f}（{f['model_commission'].sum() / tot * 1e4:.1f} bp）")
if f["slippage_bps"].notna().any():
    w = f.dropna(subset=["slippage_bps"])
    print(f"相对参考价（前一日收盘）的成交滑点：按成交额加权 {(w['slippage_bps'] * w['value']).sum() / w['value'].sum():.1f} bp；回测假设 {LSE.slippage_bps:.0f} bp")
    print("  注：这个数含隔夜跳空，不只是买卖价差；样本多了才有意义。")

# 策略净值：资金 − 买入花的钱 + 卖出收的钱 − 佣金 + 持仓市值
capital = float(SETTINGS.get("strategy", {}).get("capital", 50_000))
closes = universe.closes_base("GBP")
pos = (f["sign"] * f["shares"]).groupby(f["symbol"]).sum()
cash = capital - (f["sign"] * f["value"]).sum() - f["commission"].fillna(0).sum()
mv = sum(q * closes[s].iloc[-1] for s, q in pos.items() if s in closes)
print(f"\n== 策略净值（数据截至 {closes.index[-1].date()}）==\n资金 £{capital:,.0f} → 现金 £{cash:,.0f} + 持仓 £{mv:,.0f} = £{cash + mv:,.0f}（{(cash + mv) / capital - 1:+.2%}）")
print("持仓:", {k: v for k, v in pos.items() if v})
