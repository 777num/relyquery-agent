"""Tool error classification, safe retry and business-result adaptation."""

# ruff: noqa: RUF003 -- Chinese teaching notes use Chinese punctuation.

from __future__ import annotations

import ast
import asyncio
import logging
import sqlite3
from typing import TYPE_CHECKING, Any

from sqlalchemy.exc import DBAPIError
import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from data_agent.main_graph.contracts import (
    ToolErrorCode,
    ToolResult,
)
from data_agent.sql_graph.inspection import business_sources, query_semantics
from data_agent.sql_graph.outputs import QueryResult
from data_agent.sql_graph.validation import SQLValidator

if TYPE_CHECKING:
    from langchain_community.utilities.sql_database import SQLDatabase


logger = logging.getLogger(__name__)


def classify_sql_error(message: str) -> ToolErrorCode:
    """The old execution node has already converted its native exception to text."""
    if not message.startswith("Query execution failed: "):
        return ToolErrorCode.SQL_ERROR  # SQL validation failed before execution.
    first_line = message.splitlines()[0]
    reason = first_line.removeprefix("Query execution failed: ")
    for prefix in ("(sqlite3.OperationalError) ", "(sqlite3.DatabaseError) "):
        reason = reason.removeprefix(prefix)
    # 只匹配已知 SQLite 锁异常，不因错误文本中恰好出现 locked 就重试。
    locked = reason in {
        "database is locked",
        "database table is locked",
        "database schema is locked",
    } or reason.startswith((
        "database table is locked: ",
        "database schema is locked: ",
    ))
    if (
        first_line.startswith("Query execution failed: (sqlite3.OperationalError) ")
        and locked
    ):
        return ToolErrorCode.SQL_TRANSIENT_ERROR
    if reason in {
        "attempt to write a readonly database",
        "not authorized",
        "authorization denied",
    } or (reason.startswith("access to ") and reason.endswith(" is prohibited")):
        return ToolErrorCode.SQL_PERMISSION_DENIED
    if (
        reason.startswith(("no such column:", "no such table:"))
        or "syntax error" in reason
    ):
        return ToolErrorCode.SQL_ERROR
    return ToolErrorCode.NL2SQL_ERROR


def is_safe_read_query(sql: str) -> bool:
    """A conservative retry allowlist for this SQLite sales demo, not a SQL gateway."""
    try:
        statements = sqlglot.parse(sql, read="sqlite")
    except ParseError:
        return False
    if len(statements) != 1 or not isinstance(statements[0], exp.Select):
        return False
    query = statements[0]
    pure_functions = {
        "SUM",
        "ROUND",
        "COUNT",
        "AVG",
        "MIN",
        "MAX",
        "COALESCE",
        "ABS",
        "CAST",
    }
    return (
        query.find(exp.Into) is None
        and not any(query.find_all(*SQLValidator.WRITE_STATEMENTS))
        and all(
            function.sql_name() in pure_functions
            for function in query.find_all(exp.Func)
        )
    )


async def retry_read_query_once(
    db: SQLDatabase, sql: str, *, context: dict | None = None
) -> ToolResult:
    """Retry exactly the failed SELECT once; never regenerate SQL or rerun the graph."""
    logger.warning(
        "Retrying read-only SQLite query: code=SQL_TRANSIENT_ERROR attempt=2/2"
    )
    try:
        raw = await asyncio.to_thread(db.run, sql)
        result = QueryResult(columns=["result"], rows=[[raw]], metadata={"raw": True})
        return adapt_query_result(sql, result, attempts=2, context=context)
    except Exception as exc:  # noqa: BLE001 - second attempt must also become a tool result
        cause = exc.orig if isinstance(exc, DBAPIError) else exc
        native_code = (getattr(cause, "sqlite_errorcode", 0) or 0) & 0xFF
        codes = {
            sqlite3.SQLITE_BUSY: ToolErrorCode.SQL_TRANSIENT_ERROR,
            sqlite3.SQLITE_LOCKED: ToolErrorCode.SQL_TRANSIENT_ERROR,
            sqlite3.SQLITE_READONLY: ToolErrorCode.SQL_PERMISSION_DENIED,
            sqlite3.SQLITE_AUTH: ToolErrorCode.SQL_PERMISSION_DENIED,
            sqlite3.SQLITE_PERM: ToolErrorCode.SQL_PERMISSION_DENIED,
            sqlite3.SQLITE_ERROR: ToolErrorCode.SQL_ERROR,
        }
        return ToolResult(
            ok=False,
            data={"sql": sql},
            error_code=codes.get(native_code, ToolErrorCode.NL2SQL_ERROR),
            error=str(exc),
            attempts=2,
        )


def adapt_query_result(
    sql: str, result: QueryResult, *, attempts: int = 1, context: dict | None = None
) -> ToolResult:
    # SQL 执行成功不等于业务查询成功；先检查当前数据库中可用的业务表来源。
    sources = business_sources(sql, set((context or {}).get("business_tables", [])))
    if not sources:
        return ToolResult(
            ok=False,
            data={"sql": sql, "business_sources": []},
            error_code=ToolErrorCode.NO_BUSINESS_DATA_SOURCE,
            error="Cannot retrieve the requested business data: no verified business table source in SQL. This is not a database execution error.",
            attempts=attempts,
        )
    rows = _query_rows(result)
    return ToolResult(
        ok=True,
        data={
            "sql": sql,
            "rows": rows,
            "row_count": len(rows),
            "query_semantics": query_semantics(sql),
            "business_context": context,
            "business_sources": sources,
        },
        attempts=attempts,
    )


def _query_rows(result: QueryResult) -> list[list[Any]]:
    if not result.metadata.get("raw"):
        return result.rows
    # 原节点把 SQLDatabase.run 的结果存成字符串；安全解析它，不重新执行 SQL。
    raw = result.rows[0][0] if result.rows else ""
    rows = ast.literal_eval(raw) if raw else []
    if not isinstance(rows, list) or any(
        not isinstance(row, (list, tuple)) for row in rows
    ):
        raise ValueError("Unsupported raw SQL result format")
    return [list(row) for row in rows]
