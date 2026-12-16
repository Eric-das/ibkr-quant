"""流水账：调仓目标、发出的订单、成交回报、账户快照。全部存 PostgreSQL，复盘（第 7 步）读这里。"""
from __future__ import annotations

import json

import pandas as pd
import sqlalchemy as sa

from .db import engine

_DDL = """
create table if not exists targets (
    id         serial primary key,
    asof       date        not null unique,      -- 信号用到的最后一根日线
    created_at timestamptz not null default now(),
    capital    double precision not null,
    weights    jsonb       not null,
    status     text        not null default 'open',   -- open / done / expired
    note       text
);
create table if not exists orders (
    id          serial primary key,
    ts          timestamptz not null default now(),
    target_id   integer,
    account     text,
    symbol      text not null,
    action      text not null,
    quantity    double precision not null,
    limit_price double precision,     -- 交易所报价单位
    ref_price   double precision,     -- 同上：下单时参考的最新收盘价
    price_scale double precision,
    order_id    integer,
    perm_id     bigint,
    status      text,
    message     text
);
create table if not exists fills (
    exec_id     text primary key,
    ts          timestamptz not null,
    account     text,
    symbol      text not null,
    side        text not null,
    shares      double precision not null,
    price       double precision not null,   -- 交易所报价单位
    currency    text,
    exchange    text,
    order_id    integer,
    perm_id     bigint,
    commission  double precision,
    commission_currency text
);
create table if not exists snapshots (
    ts        timestamptz primary key default now(),
    account   text,
    nlv       double precision,
    currency  text,
    positions jsonb
)
"""


def init() -> None:
    with engine.begin() as c:
        for stmt in filter(None, (s.strip() for s in _DDL.split(";"))):
            c.execute(sa.text(stmt))


def save_target(asof, capital: float, weights: pd.Series, note: str = "") -> int:
    with engine.begin() as c:
        return c.execute(sa.text(
            "insert into targets (asof, capital, weights, note) values (:a, :c, cast(:w as jsonb), :n) "
            "on conflict (asof) do update set note = targets.note returning id"),
            {"a": pd.Timestamp(asof).date(), "c": capital, "w": json.dumps({k: float(v) for k, v in weights.items()}), "n": note}).scalar()


def latest_target() -> dict | None:
    with engine.connect() as c:
        row = c.execute(sa.text("select id, asof, created_at, capital, weights, status from targets order by asof desc limit 1")).mappings().first()
    return dict(row) if row else None


def set_target_status(target_id: int, status: str, note: str = "") -> None:
    with engine.begin() as c:
        c.execute(sa.text("update targets set status = :s, note = coalesce(nullif(:n, ''), note) where id = :i"),
                  {"s": status, "n": note, "i": target_id})


def record_orders(rows: list[dict]) -> None:
    if not rows:
        return
    cols = ["target_id", "account", "symbol", "action", "quantity", "limit_price", "ref_price", "price_scale",
            "order_id", "perm_id", "status", "message"]
    with engine.begin() as c:
        c.execute(sa.text(f"insert into orders ({', '.join(cols)}) values ({', '.join(':' + k for k in cols)})"),
                  [{k: r.get(k) for k in cols} for r in rows])


def record_fills(rows: list[dict]) -> int:
    """按 exec_id 去重写入。佣金回报可能晚到，所以重复的行会更新佣金。返回新写入的行数。"""
    if not rows:
        return 0
    cols = ["exec_id", "ts", "account", "symbol", "side", "shares", "price", "currency", "exchange",
            "order_id", "perm_id", "commission", "commission_currency"]
    new = 0
    with engine.begin() as c:
        for r in rows:
            exists = c.execute(sa.text("select 1 from fills where exec_id = :e"), {"e": r["exec_id"]}).first()
            new += 0 if exists else 1
            c.execute(sa.text(
                f"insert into fills ({', '.join(cols)}) values ({', '.join(':' + k for k in cols)}) "
                "on conflict (exec_id) do update set commission = coalesce(excluded.commission, fills.commission), "
                "commission_currency = coalesce(excluded.commission_currency, fills.commission_currency)"),
                {k: r.get(k) for k in cols})
    return new


def record_snapshot(account: str, nlv: float, currency: str, positions: dict) -> None:
    with engine.begin() as c:
        c.execute(sa.text("insert into snapshots (account, nlv, currency, positions) values (:a, :n, :c, cast(:p as jsonb))"),
                  {"a": account, "n": nlv, "c": currency, "p": json.dumps(positions)})


def read(table: str) -> pd.DataFrame:
    assert table in {"targets", "orders", "fills", "snapshots"}
    return pd.read_sql(sa.text(f"select * from {table} order by 1"), engine)
