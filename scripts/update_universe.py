"""把策略股票池（伦敦 UCITS ETF）的日线拉进 PostgreSQL。端口用环境变量 IB_PORT（模拟盘 7497）。
    IB_PORT=7497 IB_CLIENT_ID=12 python scripts/update_universe.py --duration "8 Y"   # 第一次
    IB_PORT=7497 IB_CLIENT_ID=12 python scripts/update_universe.py                    # 之后增量
"""
import argparse

from ibkr_quant.data.fetch import historical_bars
from ibkr_quant.db import init_db, last_ts, upsert_bars
from ibkr_quant.ibkr_client import ib_session
from ibkr_quant.universe import instruments

ap = argparse.ArgumentParser()
ap.add_argument("--duration", default=None)
args = ap.parse_args()
init_db()
with ib_session() as ib:
    for inst in instruments():
        dur = args.duration or ("8 Y" if last_ts(inst.symbol) is None else "3 M")
        df = historical_bars(ib, inst.contract(), duration=dur, bar_size="1 day", what_to_show="TRADES")
        if df.empty:
            print(inst.symbol, "没有数据"); continue
        df = df[df["close"] > 0]
        print(inst.symbol, "写入", upsert_bars(df, inst.symbol), "行", df.index[0].date(), "~", df.index[-1].date(),
              "最新", df["close"].iloc[-1], "×", inst.price_scale)
