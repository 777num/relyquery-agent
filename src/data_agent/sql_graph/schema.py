"""Format database schema and examples for SQL generation; no YAML loading."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from data_agent.shared.configuration import DataAgentConfig


class SchemaFormatter:
    """Formats configuration schemas for LLM context."""

    @staticmethod
    def format_schema_context(agent_config: DataAgentConfig) -> str:
        """Format table schemas into a context string for the LLM."""
        if not agent_config.table_schemas:
            return ""

        lines = ["Available tables and their schemas:", ""]

        for table in agent_config.table_schemas:
            lines.append(f"Table: {table.name}")
            if table.description:
                lines.append(f"Description: {table.description}")
            lines.append("Columns:")

            for col in table.columns:
                col_line = f"  - {col.name} ({col.data_type}): {col.description}"
                if col.allowed_values:
                    values_str = ", ".join(
                        f"'{k}' = {v}" for k, v in col.allowed_values.items()
                    )
                    col_line += f" [Allowed: {values_str}]"
                if col.constraints:
                    col_line += f" [Constraints: {', '.join(col.constraints)}]"
                if col.formatting:
                    col_line += f" [Format: {col.formatting}]"
                lines.append(col_line)

            if table.sample_rows:
                lines.append("")
                lines.append(f"Sample rows from {table.name}:")
                col_names = list(table.sample_rows[0].keys())
                lines.append("  " + "\t".join(col_names))
                for row in table.sample_rows[:3]:
                    row_values = [str(row.get(c, ""))[:50] for c in col_names]
                    lines.append("  " + "\t".join(row_values))

            lines.append("")

        return "\n".join(lines)

    @staticmethod
    def format_few_shot_examples(agent_config: DataAgentConfig) -> str:
        """Format few-shot examples into a context string for the LLM."""
        if not agent_config.few_shot_examples:
            return ""

        lines = ["Here are some example questions and their SQL queries:", ""]

        for i, ex in enumerate(agent_config.few_shot_examples, 1):
            lines.extend([
                f"Example {i}:",
                f"Question: {ex.question}",
                f"SQL: {ex.sql_query}",
                f"Answer: {ex.answer}",
                "",
            ])

        return "\n".join(lines)
