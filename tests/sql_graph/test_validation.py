from data_agent.sql_graph.validation import (
    SQLValidator,
    ValidationStatus,
)


def test_validator_adds_limit():
    # 1. 创建验证器，最大允许返回100行
    validator = SQLValidator(
        dialect="sqlite",
        max_limit=100,
    )

    # 2. 准备一条没有 LIMIT 的 SQL
    sql = "SELECT * FROM orders"

    # 3. 调用真实验证器
    result = validator.validate(sql)

    # 4. 检查结果
    assert result.status == ValidationStatus.VALID
    assert "LIMIT 100" in result.query


def test_validator_blocks_delete():
    validator = SQLValidator(dialect="sqlite")

    sql = "DELETE FROM orders"

    result = validator.validate(sql)

    # TODO：这里由你补充断言
    assert result.status == ValidationStatus.UNSAFE
