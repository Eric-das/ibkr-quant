"""拉汇率日线写入 PostgreSQL 的 bars 表，symbol 记作 GBPUSD 这样的货币对（只有 close）。
来源：欧洲央行每日参考汇率（frankfurter.dev，免费、不需要账号）。
IBKR 模拟账户没有外汇行情权限（IDEALPRO），所以不走 TWS。
    python scripts/fetch_fx.py GBPUSD --start 2019-01-01
"""
import argparse
import json
import subprocess

import pandas as pd

from ibkr_quant.db import init_db, upsert_bars

ap = argparse.ArgumentParser()
ap.add_argument("pairs", nargs="*", default=["GBPUSD"])
ap.add_argument("--start", default="2019-01-01")
args = ap.parse_args()
init_db()
for pair in args.pairs:
    base, quote = pair[:3], pair[3:]
    url = f"https://api.frankfurter.dev/v1/{args.start}..?base={base}&symbols={quote}"
    # 用系统 curl：python.org 版 Python 没装根证书，urllib 会报证书错误
    rates = json.loads(subprocess.run(["curl", "-sL", "-m", "60", url], check=True, capture_output=True, text=True).stdout)["rates"]
    df = pd.DataFrame({"close": {pd.Timestamp(d, tz="UTC"): v[quote] for d, v in rates.items()}}).sort_index()
    df.index.name = "date"
    print(pair, "写入", upsert_bars(df, pair), "行", df.index[0].date(), "~", df.index[-1].date(), "最新", df["close"].iloc[-1])
