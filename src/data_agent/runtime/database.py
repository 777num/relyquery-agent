"""Load the repository's real sample orders into a temporary, read-only SQLite DB."""

# ruff: noqa: RUF003 -- Chinese teaching notes use Chinese punctuation.

from __future__ import annotations

from contextlib import contextmanager
import json
from typing import TYPE_CHECKING

from langchain_community.utilities.sql_database import SQLDatabase
from sqlalchemy import Column, MetaData, Numeric, Table, Text, create_engine
from sqlalchemy.pool import StaticPool

from data_agent.runtime.paths import SALES_DATA_PATH

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


ORDERS_DATA_PATH = SALES_DATA_PATH


@contextmanager
def sales_database(data_path: Path = ORDERS_DATA_PATH) -> Iterator[SQLDatabase]:
    """The caller owns the context; closing it releases the SQLite connection."""
    orders = json.loads(data_path.read_text(encoding="utf-8"))["orders"]
    required = {"order_id", "customer_id", "order_date", "total_amount", "status"}
    if not orders or any(not required <= row.keys() for row in orders):
        raise ValueError("Order data does not match the repository's orders schema")

    # LangGraph 的同步节点可能在线程中运行，所有线程需共享这一个内存库连接。
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    metadata = MetaData()
    table = Table(
        "orders",
        metadata,
        Column("order_id", Text, primary_key=True),
        Column("customer_id", Text),
        Column("order_date", Text),
        Column("total_amount", Numeric(12, 2)),
        Column("status", Text),
    )
    try:
        metadata.create_all(engine)
        with engine.begin() as connection:
            connection.execute(table.insert(), orders)
        with engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA query_only = ON")
        yield SQLDatabase(
            engine, include_tables=["orders"], sample_rows_in_table_info=0
        )
    finally:
        engine.dispose()
