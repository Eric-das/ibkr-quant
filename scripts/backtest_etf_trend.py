"""回测 ETF 趋势模型（伦敦上市的英镑 ETF），以英镑计，按整股、带伦敦佣金和滑点，
和买入持有 VUSA（标普 500）比较，并看不同本金下成本吃掉多少。读 PostgreSQL。
    python scripts/backtest_etf_trend.py
"""
import pandas as pd

from ibkr_quant import backtest, universe
from ibkr_quant.costs import LSE, ZERO
from ibkr_quant.strategy.etf_trend import month_end_dates, target_weights

closes = universe.closes_base("GBP")
me = month_end_dates(closes.index)
start = closes.index[127]
years = (closes.index[-1] - start).days / 365.25
r = closes.pct_change(fill_method=None)
print(f"区间 {start.date()} ~ {closes.index[-1].date()}（{years:.1f} 年），以英镑计；价格不含分红")
print(f"成本假设：佣金 {LSE.commission_pct:.2%}、每单最低 £{LSE.commission_min:.0f}；滑点 {LSE.slippage_bps:.0f} bp（待用真实成交校准）\n")
bench = {"买入持有 VUSA": backtest.stats(r.loc[start:, "VUSA"]),
         "五只等权": backtest.stats(r.loc[start:].mean(axis=1))}

rows = []
for capital in (10_000, 50_000, 200_000, 1_000_000):
    gross = backtest.run_shares(closes, target_weights, me, capital, costs=ZERO)
    net = backtest.run_shares(closes, target_weights, me, capital, costs=LSE)
    g, n = backtest.stats(gross.loc[start:, "ret"]), backtest.stats(net.loc[start:, "ret"])
    tot = net[["commission", "slippage"]].sum()
    rows.append({"本金£": capital, "年化(无成本)": g["ann_return"], "年化(扣成本)": n["ann_return"],
                 "波动": n["ann_vol"], "Sharpe": n["sharpe"], "最大回撤": n["max_drawdown"],
                 "订单/年": net["n_orders"].sum() / years, "佣金£/年": tot["commission"] / years,
                 "滑点£/年": tot["slippage"] / years, "成本拖累bp/年": (g["ann_return"] - n["ann_return"]) * 1e4})
    if capital == 50_000:
        ref = net
pd.set_option("display.width", 250)
print(pd.DataFrame(rows).set_index("本金£").round(4).to_string())
print("\n基准:")
print(pd.DataFrame(bench).T.round(3).to_string())
yr = pd.DataFrame({"模型(£5万,扣成本)": ref.loc[start:, "ret"], "VUSA": r.loc[start:, "VUSA"]}).fillna(0)
print("\n分年收益:")
print(((1 + yr).groupby(yr.index.year).prod() - 1).round(3).to_string())
print("\n最新目标权重:", target_weights(closes).round(3).to_dict(), "数据截至", closes.index[-1].date())
