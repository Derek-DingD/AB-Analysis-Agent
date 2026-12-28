# AB-Analysis-Agent

AB-Analysis-Agent 帮助运营团队评估业务想法、设计 A/B 实验、分析实验结果，并据此规划下一轮实验。模型接口由服务端统一配置，兼容 OpenAI Chat Completions。

## 当前能力

- **实验分析**：上传汇总 CSV 或 Excel，可补充 PDF 背景；解析并标准化分组与指标，计算总体和分群统计结果，生成中文报告并归档。
- **报告追问**：围绕总体结论、人群差异、风险归因和下一步行动展开对话；部分统计查询直接读取已保存的证据。
- **Idea 研判**：讨论业务想法，识别七类实验变量，检索预置案例及历史实验结果；结合对应类别的作用机制、执行风险和数据需求，输出实验假设、主要风险、下一步建议和待补充的数据。
- **实验设计**：围绕一类中的一个具体动作生成并修改 A/B 草案，明确实验组、对照组、固定条件、主指标、分母、人群和观测窗口；确认后保存方案版本。
- **结果回传**：上传结果时关联已确认的方案版本，按该版本的分组角色和指标口径分析，并查找历史参考结果。
- **分析质量控制（graph 引擎）**：校验源表和结构化数据，检查报告与统计证据的一致性；报告不合格时局部重试，仍失败时保留本地结论和完整统计表。

统计计算由 Python 代码完成，模型主要负责研判、解释和方案建议。当前比例指标使用双侧两样本比例 Z 检验，以 `p < 0.05` 标记显著；转化数小于 5 时，现有实现会按 5（不超过组内总数）参与计算，并在统计表中标注。

## 使用流程与单变量约束

可以先上传历史数据并查看报告，也可以直接在实验设计页提出 Idea。典型流程为：

```text
提出 Idea → 研判并补充数据 → 生成和修改草案 → 确认方案版本
                                              ↓
提出下一轮想法 ← 查看报告并追问 ← 关联该版本上传实验结果
```

**每轮实验只调整一类中的一个具体动作，其余条件保持一致。** 当前支持以下七类变量：

| 变量类别 | 可讨论的调整对象示例 |
| --- | --- |
| 优惠／服务权益 | 折扣、券、换新补贴、分期、会员、虚拟或实物赠礼 |
| 触达方式 | 渠道、触达频次、时点或内容中的一项 |
| 界面与体验 | 门店陈列、产品演示、页面布局、文案或操作流程 |
| 库存 | 库存数量、备货或补货中的一个具体动作 |
| 活动方案 | 参与门槛、活动流程或其他单项活动机制 |
| 销售培训 | 培训内容、形式、频次、话术或工具 |
| 销售激励 | 奖励对象、达标口径、周期或发放规则 |

例如，比较触达方式时，优惠类型、力度与适用条件保持一致；比较优惠或服务权益时，触达方式保持一致。同属一类也不能同时更改多个动作。如果 Idea 涉及多类且尚未明确本轮变量，需要先在讨论中选定，再生成草案；可以用“只调整库存”等说明明确类别。

类别识别和单变量校验属于规则与模型辅助检查，仍需人工确认具体动作、执行条件和分组单位。门店、团队或共享库存等干预的研判会提示组间污染及分组层级风险；当前统计模块仍使用比例 Z 检验，未实现聚类随机实验的专用统计推断。

新建方案默认 A 为实验组、B 为对照组，也可在方案中指定对照组。结果分析以关联的方案版本为准。历史结果只有在干预、共同条件、主指标、分母、人群及窗口等条件匹配时才列为可比结果，其他案例作为设计参考。

## 本地运行

需要 Python 3.10 或更新版本，以及 Node.js 22.12 或更新版本。安装依赖并配置模型：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
npm --prefix frontend ci
cp .env.example .env
```

在 `.env` 填写 `AB_AGENT_MODEL` 和 `AB_AGENT_API_KEY`。默认接口地址为 `https://api.openai.com/v1`。使用其他支持 Chat Completions 的提供商时，把 `AB_AGENT_API_URL` 改为对应的 API 基础地址。原生运行时可使用本机 HTTP 模型服务，模型名仍需填写。密钥保存在后端环境变量中。

```bash
./start.sh
```

打开 http://127.0.0.1:5173，点击右上角的模型状态，再点击「验证 API」。可以分别执行 `./start.sh backend` 和 `./start.sh frontend`。Docker 用户可在配置 `.env` 后使用 `./start.sh docker`。容器内的 localhost 指容器本身。

后端默认地址为 http://127.0.0.1:8000，接口文档位于 http://127.0.0.1:8000/docs。前端通过 Vite 将 `/api` 请求代理到后端。

### 模型与分析引擎配置

| 环境变量 | 用途 | 未配置时的默认值 |
| --- | --- | --- |
| `AB_AGENT_API_URL` | Chat Completions API 基础地址 | `https://api.openai.com/v1` |
| `AB_AGENT_API_KEY` | 模型接口密钥 | 空 |
| `AB_AGENT_MODEL` | 模型名称 | 空，需配置 |
| `AB_AGENT_TIMEOUT_SECONDS` | 模型客户端默认超时秒数，部分调用会单独指定 | `90` |
| `AB_AGENT_DEFAULT_ENGINE` | 分析默认引擎：`legacy` 或 `graph` | `legacy` |
| `AB_AGENT_PARSING_POLICY` | 数据解析策略：`legacy`、`auto` 或 `strict` | `auto` |

**当前本地配置使用 `graph`。** 本地 `.env` 已设置：

```dotenv
AB_AGENT_DEFAULT_ENGINE=graph
```

通过 `./start.sh` 启动时会加载 `.env`，因此本地默认执行 LangGraph 分析流程。未配置 `AB_AGENT_DEFAULT_ENGINE` 时，代码默认使用 `legacy`；新环境仅复制 `.env.example` 也不会自动启用 `graph`。修改配置后需重启后端。

分析接口可通过请求参数 `engine` 显式选择引擎；未传时使用服务端加载配置后的默认值。

## LangGraph 流程编排

项目有三张独立的图。每张图使用 `StateGraph(dict)`，节点接收状态字典并返回更新后的状态，通过固定边或条件边决定下一步，调用 `compile()` 构建，再通过 `invoke()` 执行。业务界面和服务层串联这三条流程。

### 1. 实验分析图

实现：[app/pipeline/runtime.py](app/pipeline/runtime.py)，状态模型：[app/pipeline/state.py](app/pipeline/state.py)，校验规则：[app/pipeline/validation.py](app/pipeline/validation.py)。仅在分析引擎为 `graph` 时执行，当前版本标记为 `graph-v2`。

```text
ingest_node → normalize_node → validate_data_node → stats_node
                                                       ↓
                                                  report_node ←────────┐
                                                       ↓               │
                                               validate_report_node    │
                                                 ├─ 通过 → persist_node → END
                                                 ├─ 可重试 ────────────┘
                                                 └─ 不可重试或耗尽次数
                                                      ↓
                                               local_report_node
                                                      ↓
                                                 persist_node → END
```

状态依次增加文件元数据、`structured_data`、`data_validation`、`stats_output`、`stat_rows`、`final_report` 和已保存的会话 ID；报告循环通过 `report_attempts`、`report_quality`、`report_issues` 与 `report_degraded` 记录尝试次数、质量状态、失败原因和是否降级。DataFrame 通过按 `trace_id` 索引的进程内上下文传递。

当前本地默认使用 `graph`，`legacy` 继续保留，作为未配置引擎时的默认值；两种引擎的统计计算和首轮报告提示词共用原实现。Graph 校验重复总体行、重复分段、有效分组、有限非负计数、分母及比例检验的分子范围；缺失的次要指标保留为“数据不足”，不丢弃其他可用结果。已确认方案沿用其对照组和主指标校验。

报告校验检查完整统计表、模型调用与背景引用状态，以及可识别的比例、计数、p 值、组别方向和显著性冲突。默认最多尝试生成报告两次；仅重试报告，不重复解析和统计，后续请求附带校验反馈。代码调用方可用 `AgentRuntime(max_report_attempts=...)` 设置总尝试次数，取值限制为 1 至 3。仍不合格时，保留与 legacy 同源的程序结论和全部表格，提示解读失败。规则检查无法保证识别全部语义错误。

接口返回 `validation.data` 和 `validation.report`，包含数据提示、报告尝试次数、是否降级及失败原因。降级报告不进入成功结果缓存，缓存也区分 PDF 背景和方案分组设置。

保存回调独立重试，保存失败不触发整场分析重跑。数据校验失败返回 HTTP 422，不能通过 legacy 回退绕过；非重试型模型 HTTP 错误沿用原有报错行为。图运行基础故障仍可回退到 `legacy`。报告文件与审计数据库的归档在图执行结束后完成。目前未接入持久化检查点，尚不支持进程重启后的断点恢复。

### 2. Idea 研判图

实现：[backend/services/idea_review_service.py](backend/services/idea_review_service.py)。

```text
retrieve_cases → prepare_assessment ── use_model=true ─→ assess_with_model → END
检索相关案例      生成本地研判         └─ 否 ─────────────────────────────→ END
```

案例检索使用标签匹配与打分排序，来源包括预置案例及已归档的实验结果。本地规则先生成基础研判，启用模型后再结合上下文改进。模型输出需通过结构、引用 ID、数值断言和完整性校验；接口失败或输出不合格时保留本地研判。讨论记录在图执行后保存。

七类变量的识别词表和别名集中在 [experiment_variables.py](backend/services/experiment_variables.py)。分类研判提示词集中在 [idea_review_prompts.py](backend/services/idea_review_prompts.py)，分别关注权益成本、触达漏斗、体验阻力、库存可得性、活动参与机制、培训行为转化和激励副作用；多轮讨论会结合最新补充、已有数据和上一轮模型研判更新判断。

### 3. 实验草案图

实现：[backend/services/experiment_service.py](backend/services/experiment_service.py)。

```text
retrieve_evidence → prepare_draft ── 启用模型且无变量冲突 ─→ request_model → validate_model → END
提取实验证据        准备基础草案     └─ 否 ────────────────────────────────────────────→ END
```

基础草案保留 Idea 中明确的干预和共同条件。模型建议通过单变量、完整性、组别条件长度及指定权益等校验后，只更新 A/B 两组条件；失败时保留基础草案。从已保存的 Idea 研判生成草案时，当前实现使用本地分支。

方案确认和版本保存由图外的 `confirm()` 完成，结果上传由分析服务关联对应版本。Idea 研判图和实验草案图当前未实现循环修正；分析图已支持报告节点的有限重试。三张图均未配置持久化 checkpoint 或人工暂停恢复机制。报告追问由 `ChatAgentRuntime` 使用普通 Python 代码完成路由、上下文构建和输出校验。

## 技术结构与数据存储

前端使用 React、Vite，后端使用 FastAPI；LangGraph 编排工作流，Pandas 处理数据，Statsmodels 完成比例检验，SQLite 保存会话与实验记录。

```text
app/
  agent/                  # 分析 Agent、模型客户端和报告生成
  calculation/            # 统计计算
  data/                   # 文件读取、数据契约和标准化
  pipeline/               # LangGraph 分析图、数据与报告校验、状态和运行日志
backend/
  api/routers/            # 分析、对话、方案和研判接口
  services/               # 业务服务、研判与草案图、七类变量词表和分类提示词
  repositories/           # SQLite 会话、方案版本和研判记录
  schemas/                # 请求及输出结构
  tests/                  # 后端测试
frontend/
  src/                    # 分析对话、Idea 研判和实验设计界面
  tests/                  # 前端交互测试
reports/                  # Markdown 分析报告归档
.cache/                   # 上传文件、数据库等运行数据
```

运行数据默认保存在项目目录：

- `.cache/uploads/`：上传文件。
- `.cache/chat_sessions.db`：会话、消息、实验方案版本和 Idea 研判记录。
- `.cache/experiment_reports.db`：分析结果审计归档。
- `reports/`：包含统计附录的 Markdown 报告。

Docker 使用 `analysis_cache` 和 `analysis_reports` 两个命名卷保存运行数据和报告。

## 开发验证

在项目根目录执行：

```bash
.venv/bin/python -m pytest
npm --prefix frontend test
npm --prefix frontend run lint
npm --prefix frontend run build
```

测试覆盖数据读取、统计与报告、模型输出校验、方案版本、Idea 讨论及结果回传等行为。分析图的专项测试位于 [test_analysis_graph.py](backend/tests/test_analysis_graph.py)，包含报告反馈重试、统计结果复用、本地降级、缓存区分和保存重试等场景，可单独执行：

```bash
.venv/bin/python -m pytest backend/tests/test_analysis_graph.py
```

自动化测试不能替代配置实际模型接口后的端到端验证。
