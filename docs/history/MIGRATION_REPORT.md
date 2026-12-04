> 历史版本材料：旧文件名/断点不代表当前布局。请从 [当前阅读地图](../debugging.md) 开始。

> 源码已重新整理：当前入口为 main.py，SQL 实现在 nl2sql.py。本文的阶段记录和旧位置属于历史信息，当前阅读路径见 [READ_CODE.md](READ_CODE.md)。

# RelyQuery Agent 独立迁移报告

展示名称：RelyQuery Agent；仓库名称：relyquery-agent；中文介绍：面向可靠数据查询的智能体系统。

## 迁移方式与归属

从原 langchain_data_agent 工作区的实际文件安全复制，包含未提交的项目成果，不移动、删除、重置或回写原项目。复制后对原 107 个候选文件逐一复核 SHA-256，全部未变。未读取或复制原 .env。

原工作区 origin 为 https://github.com/777num/langchain_data_agent.git，upstream 为 https://github.com/eosho/langchain_data_agent.git。上游 MIT 及 Copyright (c) 2025 Ernest Oshokoya 完整保留。新仓库没有继承 .git 历史，没有配置远程，也没有提交或 push。

## 文件清点（迁移前快照）

共复制 106 个源文件：

| 分类 | 数量 |
| --- | ---: |
| src | 54 |
| tests | 11 |
| scripts 与本地数据 | 16 |
| docs 与精选证据 | 14 |
| 根目录依赖、许可证、README 等 | 9 |
| .github 配置 | 1 |
| .vscode 本机调试配置 | 1 |

排除 21585 个源文件：虚拟环境 21370、Git 内部文件 133、缓存 61、完整日志 13、构建/包元数据 6、真实 .env 1、空凭证示例 1。数量按文件计，不是目录数，也不包含新创建的虚拟环境。

新项目另新增本报告及 docs/evidence/relyquery_migration.json 两个交付文件；运行检查记录留在忽略的 .migration-checks/。源项目的完整模型日志没有复制；已有精选 JSON 作为历史结论保留，不构成新的模型实验。

## 命名与安全适配

README、演示/架构/实习/Provider 文档使用新展示名称；README 新增 Upstream & Attribution。原 README 参考说明保留并明确归属上游。

内部 data_agent、ReliableDataAgent、State、import、RELIABLE_* 环境变量、脚本文件名仍保留。pyproject 分发名 data-agent 和 uv.lock 不变，避免引入兼容性与重新锁定风险；包重命名为以后可选工作。

只在新副本将 YAML 远程服务标识替换为占位符；将上游 A2A 示例字面量 token 改为 DATA_AGENT_A2A_TOKEN 环境变量。它仍是独立的可选外部服务示例，未执行。原空 credentials.sample.json 不复制，BigQuery 等远端配置需使用自己的安全凭证，不属于本地演示验收。

.gitignore 额外覆盖 .env.*（保留 .env.example）、凭证文件、数据库、缓存和迁移检查记录。新目录不含 .env/.env.local 或历史 logs。对可发布文件做文件名、已知密钥格式、字面量鉴权、绝对个人路径和完整响应 JSON 扫描，无命中；这是辅助检查，不是全面防泄漏保证。

## 独立环境与验证

在新目录执行，未使用原虚拟环境安装或运行测试：

```powershell
uv sync --frozen --extra dev --python 3.12 --link-mode copy
.\.venv\Scripts\ruff.exe check --no-fix --no-cache src/data_agent/reliable scripts/reliable_data_demo.py tests/test_delivery_demo.py
.\.venv\Scripts\ruff.exe format --check --no-cache src/data_agent/reliable scripts/reliable_data_demo.py tests/test_delivery_demo.py
.\.venv\Scripts\python.exe -X utf8 -B -m pytest -q -p no:cov -p no:cacheprovider -o addopts= --basetemp .migration-checks/pytest-temp tests --tb=short
.\.venv\Scripts\python.exe -X utf8 -B scripts/reliable_data_demo.py --mock --scenario success
.\.venv\Scripts\python.exe -X utf8 -B scripts/reliable_data_demo.py --mock --scenario failure
```

Python 3.12.15，锁定安装 270 个包；LangGraph 1.0.5、LangChain 1.2.0、SQLGlot 28.3.0。使用 copy 模式安装包，代码导入指向本项目 src，sys.path 不引用原项目。独立依赖环境仍依赖本机 Python 基础运行时，不是打包后的独立可执行程序。

| 检查 | 实际结果 |
| --- | --- |
| 首次离线测试 | 79 passed，3 个 setup error；系统共享 pytest 临时目录权限拒绝 |
| 使用新项目隔离临时目录重跑 | **82 passed in 16.21s**，未删除/跳过测试或修改业务断言 |
| Reliable 范围 Ruff/格式 | 均通过，9 个 Python 文件的格式检查通过 |
| 全仓 Ruff | **未通过，229 项**；原工作区同样 229 项，迁移新增诊断 0，没有批量修复 |
| Mock 成功 | exit 0；真实 SQL 返回 31377.76，两个工具及最终口径一致 |
| Mock 失败 | exit 1（预期）；NO_BUSINESS_DATA_SOURCE / business_failure，友好失败说明 |
| 真实模型 API | **0 次**，没有复制密钥或使用 Mock 冒充新真实测试 |

--basetemp 路径用于本项目专属测试临时文件，pytest 可能清空该路径。请只指定项目内专用临时目录，勿指向业务数据或原项目。此次生成的临时 SQLite 测试文件验证后清理；检查结果保留在 .migration-checks/，不进入 Git。

## Git、VS Code 与公开条件

使用全新 main 分支，未继承原历史、未配置 remote。安全检查完成后只暂存可发布文件供首次提交审阅，不创建提交、不配置 GitHub、不 push。忽略 .env、.venv、完整日志、缓存及本机检查记录；.vscode 仍按原规则忽略，已复制的本机通用调试配置可使用。

用 VS Code 打开 relyquery-agent 文件夹，选择该目录 .venv/Scripts/python.exe。现有 Debug NL2SQL Observation 仍用于学习测试；CLI 命令见上方及演示文档。不要录制密钥文件或忽略目录的原始检查日志。

安全复制与离线运行验证已完成，具备准备公开仓库的基础；全仓 lint 和沿用的上游 CI 未达到全绿。发布前应明确 legacy lint 的处理/CI 范围，不能宣称所有质量门禁已通过。本轮不重构或放宽规则掩盖这些问题。

C2 后完整六题、生产部署、并发隔离和真实模型稳定性仍未验证。历史评分、Mock 与真实模型、任务正确性与路径效率的边界不因改名而改变。
