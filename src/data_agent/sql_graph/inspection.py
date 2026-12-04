"""Pure SQL AST inspection; no model, graph construction or database execution."""

# ruff: noqa: RUF003 -- Chinese teaching notes use Chinese punctuation.

from __future__ import annotations

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, SqlglotError
from sqlglot.optimizer.normalize_identifiers import normalize_identifiers
from sqlglot.optimizer.scope import Scope, build_scope


def business_sources(sql: str, allowed_tables: set[str]) -> list[str]:
    """Find reachable physical business tables, not proof of question/SQL agreement."""
    try:
        statements = sqlglot.parse(sql, read="sqlite")
        if len(statements) != 1 or statements[0] is None:
            return []
        # SQLite 的 CTE/表名不区分大小写，作用域解析也必须遵循相同规则。
        root = build_scope(normalize_identifiers(statements[0], dialect="sqlite"))
        if root is None:
            return []
        return _scope_business_sources(
            root, {name.casefold() for name in allowed_tables}
        )
    except SqlglotError:
        return []  # Cannot verify a source: fail closed at this business boundary.


def _scope_business_sources(root: Scope, allowed: set[str]) -> list[str]:
    pending = [root]
    visited = set()
    sources = set()
    while pending:
        scope = pending.pop()
        if id(scope) in visited:
            continue
        visited.add(id(scope))
        # selected_sources resolves aliases/CTEs; unused CTEs are not evidence.
        for _, source in scope.selected_sources.values():
            if isinstance(source, Scope):
                pending.append(source)
            elif (
                isinstance(source, exp.Table)
                and not source.catalog
                and source.db.casefold() in {"", "main"}
                and source.name.casefold() in allowed
            ):
                sources.add(source.name.casefold())
        # Scalar/EXISTS subqueries and UNION branches can also read real tables.
        pending.extend(scope.subquery_scopes)
        pending.extend(scope.union_scopes)
    return sorted(sources)


def query_semantics(sql: str) -> dict:
    """Describe only SQL structure; do not infer row coverage or completeness."""
    try:
        root = sqlglot.parse_one(sql, read="sqlite")
    except ParseError:
        return {"shape": "unknown"}
    if not isinstance(root, exp.Select):
        return {"shape": "other"}
    aggregates = [
        node
        for node in root.find_all(exp.AggFunc)
        if node.find_ancestor(exp.Select) is root
        and node.find_ancestor(exp.Window) is None
    ]
    single = bool(aggregates) and root.args.get("group") is None
    return {
        "shape": "single_aggregate_without_group_by" if single else "other_select",
        "outer_limit": root.args["limit"].sql(dialect="sqlite")
        if root.args.get("limit")
        else None,
        "nested_select_limit_present": any(
            node is not root and node.args.get("limit") is not None
            for node in root.find_all(exp.Select)
        ),
        "limit_note": "For a single aggregate without GROUP BY, an outer LIMIT limits aggregate result rows, not the input rows. Nested SELECT/CTE limits may restrict input; no completeness claim is inferred.",
    }
