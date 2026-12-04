"""Two typed tools; SQL generation, validation and execution stay in the old graph."""

# ruff: noqa: RUF001, RUF003 -- Chinese teaching notes use Chinese punctuation.

from __future__ import annotations

import ast
import logging
from typing import TYPE_CHECKING
from uuid import uuid4

from langchain_core.runnables import (
    RunnableConfig,  # noqa: TC002 - injected into tools by LangChain
)
from langchain_core.tools import StructuredTool
from langgraph.errors import GraphRecursionError
from sqlalchemy.exc import SQLAlchemyError

from data_agent.main_graph.contracts import (
    MetricInput,
    SalesQueryInput,
    ToolErrorCode,
    ToolResult,
)
from data_agent.main_graph.tool_policy import (
    adapt_query_result,
    classify_sql_error,
    is_safe_read_query,
    retry_read_query_once,
)
from data_agent.shared.configuration import DataAgentConfig
from data_agent.sql_graph.graph import create_sql_graph
from data_agent.sql_graph.outputs import QueryResult

if TYPE_CHECKING:
    from langchain_community.utilities.sql_database import SQLDatabase
    from langchain_core.language_models import BaseChatModel

__all__ = [
    "DELIVERED_SALES_SQL",
    "SalesTools",
    "create_sales_tools",
    "get_metric_definition",
]

DELIVERED_SALES_SQL = (
    "SELECT ROUND(SUM(total_amount), 2) AS delivered_sales "
    "FROM orders WHERE status = 'delivered'"
)
logger = logging.getLogger(__name__)


def create_sales_tools(
    llm: BaseChatModel, db: SQLDatabase, *, sql_recursion_limit: int = 16
) -> list[StructuredTool]:
    """Build the two tools without hidden function definitions."""
    return SalesTools(llm, db, sql_recursion_limit=sql_recursion_limit).as_tools()


class SalesTools:
    """Own the injected SQL graph and expose two plainly defined tool methods."""

    def __init__(
        self, llm: BaseChatModel, db: SQLDatabase, *, sql_recursion_limit: int = 16
    ) -> None:
        self.db = db
        self.sql_recursion_limit = sql_recursion_limit
        config = DataAgentConfig(
            name="orders",
            system_prompt=(
                "Generate one SQLite SELECT query using only the supplied schema. "
                "Respect the requested order status. Do not request visualization.\n"
                "{schema_context}\n{few_shot_examples}"
            ),
        )
        self.sql_graph = create_sql_graph(
            llm=llm, datasource=db, config=config, max_retries=2
        )
        self.context = _business_context(db)

    def get_metric_definition(self, metric: str) -> str:
        result = ToolResult.model_validate_json(get_metric_definition(metric))
        if result.ok:
            result.data["business_context"] = self.context
        return result.model_dump_json()

    async def query_sales_data(self, question: str, config: RunnableConfig) -> str:
        """Answer a sales question through the original NL2SQL graph and real database."""
        child_config = {
            **config,
            "configurable": {
                **config.get("configurable", {}),
                "thread_id": uuid4().hex,
            },
            "recursion_limit": self.sql_recursion_limit,
        }
        try:
            # 子图使用自己的 SQLState；把查询结果转换成工具结果。
            # P1 在绘图节点前停止，不执行模型生成的绘图代码。
            output = await self.sql_graph.ainvoke(
                {"question": question, "datasource_name": "orders"},
                config=child_config,
                interrupt_before=["visualize_data"],
            )
            if output.get("error"):
                sql = output.get("generated_sql", "")
                code = classify_sql_error(output["error"])
                if (
                    code == ToolErrorCode.SQL_TRANSIENT_ERROR
                    and self.db.dialect == "sqlite"
                    and is_safe_read_query(sql)
                ):
                    # 原子图第一次执行失败后，适配层仅补一次同 SQL 的只读执行。
                    return (
                        await retry_read_query_once(self.db, sql, context=self.context)
                    ).model_dump_json()
                return ToolResult(
                    ok=False,
                    data={"sql": sql},
                    error_code=code,
                    error=output["error"],
                ).model_dump_json()
            result = QueryResult.model_validate(output.get("result"))
            return adapt_query_result(
                output["generated_sql"], result, context=self.context
            ).model_dump_json()
        except GraphRecursionError:
            return ToolResult(
                ok=False,
                error_code=ToolErrorCode.SQL_RECURSION_LIMIT,
                error="NL2SQL step budget exhausted",
            ).model_dump_json()
        except Exception as exc:  # noqa: BLE001 - convert dependency errors at the tool boundary
            return ToolResult(
                ok=False, error_code=ToolErrorCode.NL2SQL_ERROR, error=str(exc)
            ).model_dump_json()

    def as_tools(self) -> list[StructuredTool]:
        return [
            StructuredTool.from_function(
                self.get_metric_definition,
                name="get_metric_definition",
                description=get_metric_definition.__doc__,
                args_schema=MetricInput,
            ),
            StructuredTool.from_function(
                coroutine=self.query_sales_data,
                args_schema=SalesQueryInput,
                description="Query actual orders data through NL2SQL. Use directly for ordinary all-orders totals/counts. For a named business metric, pass the definition's exact scope. Result includes real rows, observed statuses and SQL structure; it does not certify business completeness.",
            ),
        ]


def get_metric_definition(metric: str) -> str:
    """Look up a named business metric; not needed for ordinary all-orders totals/counts."""
    if metric != "delivered_sales":
        return ToolResult(
            ok=False,
            error_code=ToolErrorCode.UNKNOWN_METRIC,
            error=f"Unknown metric: {metric}",
        ).model_dump_json()
    return ToolResult(
        ok=True,
        data={
            "metric": metric,
            "definition": "仅统计已交付订单的 total_amount 合计，不包含其他订单状态。",
            "table": "orders",
            "filter": "status = 'delivered'",
            "sql": DELIVERED_SALES_SQL,
        },
    ).model_dump_json()


def _business_context(db: SQLDatabase) -> dict:
    # orders 是此工具的业务范围；必须也存在于注入数据库的可用表清单中。
    business_tables = sorted(
        name for name in db.get_usable_table_names() if name.casefold() == "orders"
    )
    try:
        values = ast.literal_eval(
            db.run("SELECT DISTINCT status FROM orders ORDER BY status")
        )
        return {
            "business_tables": business_tables,
            "observed_status_values": [row[0] for row in values],
            "source": "SELECT DISTINCT status FROM orders ORDER BY status",
            "snapshot": "agent_initialization",
        }
    except (SQLAlchemyError, ValueError, SyntaxError):
        return {
            "business_tables": business_tables,
            "observed_status_values": None,
            "source": "unavailable; do not invent status values",
        }
