"""把策略股票池（伦敦 UCITS ETF）的日线拉进 PostgreSQL。端口用环境变量 IB_PORT（模拟盘 7497）。
    IB_PORT=7497 IB_CLIENT_ID=12 python scripts/update_universe.py --duration "8 Y"   # 第一次
    IB_PORT=7497 IB_CLIENT_ID=12 python scripts/update_universe.py                    # 之后增量
平时不用单独跑：scripts/run_daily.py 每天会先更新数据。
"""
import argparse

from ibkr_quant import universe
from ibkr_quant.ibkr_client import ib_session

ap = argparse.ArgumentParser()
ap.add_argument("--duration", default=None)
args = ap.parse_args()
with ib_session() as ib:
    for sym, last in universe.update(ib, args.duration).items():
        print(sym, "最新", last)
