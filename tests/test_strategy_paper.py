import numpy as np
import pandas as pd
import pytest

from ibkr_quant import backtest
from ibkr_quant.strategy.etf_trend import month_end_dates, target_weights
from ibkr_quant.trading import paper


def _closes(n=300):
    idx = pd.date_range("2024-01-01", periods=n, freq="B", tz="UTC")
    up = 100 * (1.001 ** np.arange(n)) * (1 + 0.01 * np.sin(np.arange(n)))
    down = 100 * (0.999 ** np.arange(n)) * (1 + 0.01 * np.cos(np.arange(n)))
    return pd.DataFrame({"UP": up, "DOWN": down}, index=idx)


def test_weights_only_positive_trend_and_capped():
    w = target_weights(_closes(), cap=0.4)
    assert w["DOWN"] == 0 and w["UP"] == pytest.approx(0.4) and w.sum() <= 1


def test_weights_zero_when_history_short():
    assert target_weights(_closes(50)).sum() == 0


def test_backtest_trades_day_after_signal():
    c = _closes()
    me = month_end_dates(c.index)
    res = backtest.run(c, target_weights, me, cost_bps=0)
    first = res.index[res["UP"] > 0][0]
    assert c.index[c.index.get_loc(first) - 1] in set(me)      # 信号日的下一个交易日才有持仓


def test_refuses_live():
    with pytest.raises(paper.NotPaperError):
        paper.assert_paper(7496, ["DU123"])
    with pytest.raises(paper.NotPaperError):
        paper.assert_paper(7497, ["U1234567"])
    paper.assert_paper(7497, ["DU1234567"])


def test_plan_orders_whole_shares_and_min_trade():
    w = pd.Series({"A": 0.5, "B": 0.0}); px = pd.Series({"A": 100.0, "B": 50.0}); held = pd.Series({"A": 0.0, "B": 2.0})
    p = paper.plan_orders(w, px, held, 10_050, cash_buffer=0)
    assert p.loc["A", "delta"] == 50 and p.loc["B", "delta"] == 0     # B 只值 100 美元，小于最小交易额


def test_costs_min_commission_and_sell_fees():
    from ibkr_quant.costs import LSE, US
    c = US
    buy = c.trade(10, 100.0)
    assert buy["commission"] == 1.0 and buy["regulatory"] == 0 and buy["slippage"] == pytest.approx(0.10)
    sell = c.trade(-1000, 100.0)
    assert sell["commission"] == 5.0 and sell["regulatory"] > 0
    assert c.fx_conversion(10_000) == pytest.approx(2.0 + 0.5)
    small, big = LSE.trade(10, 100.0), LSE.trade(-1000, 100.0)
    assert small["commission"] == 1.0 and big["commission"] == pytest.approx(50.0) and big["regulatory"] == 0
    assert big["slippage"] == pytest.approx(30.0)


def test_run_shares_costs_reduce_nav_and_cash_never_negative():
    from ibkr_quant.costs import LSE, ZERO
    c = _closes()
    me = month_end_dates(c.index)
    with_cost = backtest.run_shares(c, target_weights, me, 20_000, costs=LSE)
    no_cost = backtest.run_shares(c, target_weights, me, 20_000, costs=ZERO)
    assert with_cost["nav"].iloc[-1] < no_cost["nav"].iloc[-1]
    assert with_cost["cash"].min() >= 0


def test_round_to_tick_direction():
    assert paper.round_to_tick(104.8137, 0.0025, up=True) == pytest.approx(104.815)
    assert paper.round_to_tick(104.8137, 0.0025, up=False) == pytest.approx(104.8125)
    assert paper.round_to_tick(50155.0, 1.0, up=True) == 50155.0


def test_signal_and_portfolio_are_separable():
    from ibkr_quant import portfolio
    from ibkr_quant.strategy import signals
    c = _closes()
    s = signals.trend(c)
    assert s["UP"] > 0 > s["DOWN"]
    assert portfolio.inverse_vol_long_only(s, c, cap=0.4).equals(target_weights(c, cap=0.4))
    ew = portfolio.equal_weight(s, c)
    assert ew["UP"] == ew["DOWN"] == 0.5


def test_signal_date_due_only_after_month_is_over():
    from ibkr_quant.strategy.etf_trend import signal_date_due
    idx = pd.date_range("2026-11-02", "2026-11-30", freq="B", tz="UTC")
    assert signal_date_due(idx, pd.Timestamp("2026-11-30", tz="UTC")) is None
    assert signal_date_due(idx, pd.Timestamp("2026-12-01", tz="UTC")) == idx[-1]


def _plan(weights, closes, capital):
    return paper.plan_orders(weights, closes.iloc[-1], pd.Series(0.0, index=closes.columns), capital)


def test_risk_checks_pass_and_fail():
    from ibkr_quant import risk
    c = _closes()
    w = target_weights(c)
    today = c.index[-1] + pd.Timedelta(days=1)
    assert risk.pre_trade_checks(c, w, _plan(w, c, 50_000), 50_000, today) == []
    stale = risk.pre_trade_checks(c, w, _plan(w, c, 50_000), 50_000, today + pd.Timedelta(days=10))
    assert any("过期" in p for p in stale)
    bad = c.copy(); bad.iloc[-1, 0] *= 1.5
    assert any("跳变" in p for p in risk.pre_trade_checks(bad, w, _plan(w, bad, 50_000), 50_000, today))
    heavy = pd.Series({"UP": 0.9, "DOWN": 0.0})
    assert any("上限" in p for p in risk.pre_trade_checks(c, heavy, _plan(heavy, c, 50_000), 50_000, today))
