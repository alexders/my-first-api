# 项目交接文档

> 更新时间：2026-12-09
> 用途：新开对话时，把这份文档内容发给 AI，即可无缝接续上下文。

---

## 1. 项目概况

| 项 | 内容 |
|---|---|
| 项目路径 | `e:\PythonWorkSpace\projects\my-first-api` |
| 教程 | `e:\PythonWorkSpace\Python工程能力入门教程-前端转型版.md`（12 步） |
| 技术栈 | Python 3.12 / FastAPI / SQLAlchemy / Alembic / PostgreSQL 16 + pgvector / 通义千问 / Docker / uv |
| 代码仓库 | GitHub + Gitee 双仓 |
| 线上部署 | 云服务器 Docker Compose，从 Gitee 拉取 |
| 本地连库 | SSH 隧道 `127.0.0.1:15432` → 服务器 5432 |
| 身份背景 | 前端转型，学习 Python + AI 应用开发 |

---

## 2. 学习进度：12 / 12 步（+ Skills 扩展）

| 步骤 | 状态 | 产出 |
|---|---|---|
| 1~6 工程基础 | ✅ | uv / 类型注解 / FastAPI / SQLAlchemy / Alembic / Docker / CI / 双仓部署 |
| 7 LLM 基础 | ✅ | 通义千问调用、结构化抽取（json_object + Pydantic + 重试） |
| 8 RAG 全链路 | ✅ | text-embedding-v3、pgvector、SSE 流式、usage 统计、prompt 瘦身 |
| 9 评测与可观测 | ✅ | Recall@K / MRR 评测集、K 值 A/B、request_log 表 |
| 10 Agent 与编排 | ✅ | 手写 ReAct + LangGraph 六项能力 + MCP |
| 11 性能与成本 | ✅ | 成本核算、语义缓存、意图分类 + 模型路由 |
| 12 微调与多模态 | ✅ 只读完成 | 微调/LoRA/QLoRA、多模态原理、技术选型决策框架 |
| 扩展：Agent Skills | ✅ 最小实现 | SKILL.md + 技能加载器 + read_skill 工具 |

第 11 步的 Ollama 本地模型对比（可选）未做：服务器 1.9GB 内存 / 2 核 / 无 GPU，笔记本可跑但仅限实验。

---

## 3. 项目现有能力

### 3.1 请求链路

```
用户提问
  → 问题向量化（text-embedding-v3）
  → 意图分类（qwen4-35b-a3b）
      ├─ chat：查语义缓存 → 命中直接返回
      │         未命中 → qwen4-35b-a3b 回答（不传工具）→ 写缓存
      └─ query / write / recall / unknown：
                qwen4-max + 三业务工具 + read_skill → 不写缓存
  → 业务请求注入技能目录；命中技能时 read_skill 读取 SKILL.md 正文
  → 写操作（add_expense）发生后清空该会话缓存
  → request_log 记录 intent / embedding / llm_tool / llm_answer / cache_hit
```

- SSE 流式接口：`GET /chat/stream?conversation_id=X&message=Y`
- 最近 10 条历史 + 按需检索
- `system prompt` 每次请求动态注入日期，时区 `Asia/Shanghai`

### 3.2 意图分类（`services/intent.py`）

| 标签 | 含义 | 路由 |
|---|---|---|
| `chat` | 打招呼、闲聊、情绪、建议、日程安排 | qwen4-35b-a3b，不传工具，可缓存 |
| `query` | 查支出、金额、统计 | qwen4-max + 工具 |
| `write` | 记账、补记支出 | qwen4-max + 工具 |
| `recall` | 回忆过去说过的话 | qwen4-max + 工具 |
| `unknown` | 无法判断 | 按业务处理，走 qwen4-max |

- 分类失败或解析失败一律返回 `unknown`，走安全路径
- 测试结果：17/17 正确（含报告类），危险误判（业务→闲聊）0

### 3.3 Agent 工具（`services/agent.py`）

| 工具 | 用途 | 实现 |
|---|---|---|
| `search_memory` | 回忆聊天原话 | pgvector 相似度 + 日期过滤 |
| `query_expenses` | 查精确账目 | SQL + 汇总 |
| `add_expense` | 记账 | SQL 写入 + 判重 |
| `read_skill` | 按需加载技能正文 | 读取 `skills/*/SKILL.md`，白名单校验 |

工具描述已加入负向约束：

- `search_memory` 不用于查金额、统计、安排日程、做计划、给建议、闲聊
- `add_expense` 只在当前消息明确要求记账时调用，历史有账目也不重复记

### 3.4 语义缓存（`services/semantic_cache.py`）

- 表 `semantic_cache`：`conversation_id` / `query` / `query_embedding(Vector 1024)` / `answer` / `hit_count` / `created_at`
- 相似度阈值 `0.95`（cosine 距离 < 0.05）
- TTL 60 分钟
- 只缓存 `intent == "chat"` 且未调用任何工具的请求
- 命中后跳过 LLM，直接返回缓存答案
- `add_expense` 写成功后清空该会话缓存

实测：

| 场景 | 结果 |
|---|---|
| 精确重复 | 4.1s → 2.25s（本地 SSH 隧道环境，生产 DB 本地会更快） |
| 换说法 5 句 | 0/4 命中（0.95 阈值） |
| 相似度 | 你好 1.0、嗨你好呀 0.885、早上好 0.822、hello 0.811、在吗 0.629 |

结论：0.95 阈值下语义缓存主要用于“重复问同一句”，降阈值收益小、误命中风险大。

### 3.5 数据表

- `items` / `conversations` / `messages`（含 1024 维 embedding）
- `request_log`：每次调用一行
  - `request_id` / `round_no` / `call_type` / `model` / `tool_names` / `cached_token`
  - `call_type`：`intent` / `embedding` / `llm_tool` / `llm_answer` / `cache_hit` / `legacy`
- `expenses`：`amount Numeric(10,2)` / `spent_at Date` / `category` / `note` / `conversation_id`
- `semantic_cache`：语义缓存
- `checkpoints` 系列：LangGraph 自管，不归 Alembic

### 3.6 学习与验证脚本（`scripts/`）

- `cost_report.py`：按 request_id 聚合成本，输出总览 / 分类 / 模型 / 按天 / 数据质量
- `demo_intent.py`：意图分类器准确率与危险误判
- `demo_model_route.py`：qwen4-35b-a3b vs qwen4-max 工具路由对比
- `demo_model_quality.py`：两个模型的回答质量、token、耗时对比
- `demo_langgraph.py` / `demo_interrupt.py` / `demo_interrupt_pg.py`
- `demo_langgraph_mcp.py` / `mcp_server.py`
- `demo_expense_query.py` / `demo_dedup_expense.py`
- `export_eval_candidates.py`：从 `messages` 表导出真实提问，去重后作为评测集候选，标签需人工标注
- `metrics_report.py`：从 `request_log` 汇总延迟分位、缓存命中率、成本与按天趋势

### 3.7 Skills（`services/skills.py` + `skills/`）

- 每个技能一个目录：`skills/<name>/SKILL.md`
- frontmatter 的 `name` + `description` 是路由依据
- `list_skills()`：业务请求只注入目录，约 50~100 token
- `read_skill(name)`：命中时读取正文，白名单校验，去掉 frontmatter
- 首个技能：`monthly-expense-report`，流程为 read_skill → query_expenses → 按模板输出
- 实测报告请求：3 轮 qwen4-max，约 2.9 分，7.4 秒

### 3.8 测试与评测（`test/`）

两层分工，互不替代：

| 层 | 位置 | 覆盖 | 触发 | 成本 |
|---|---|---|---|---|
| 离线集成测试 | `test/test_chat_flow.py` | 各类场景的代码决策 | 每次 `pytest` | 0，约 0.15 秒 |
| 在线评测 | `test/test_intent_eval.py` | 意图分类准确率 | `RUN_LLM_TESTS=1` 手动 | 约 0.3 分/轮 |

- `test/fakes.py`：FakeClient 按脚本依次返回意图 JSON / 带 tool_calls 的流式分片 / 文本，并记录每次 `create` 的参数（用于断言有没有传 tools、用了哪个模型）
- `services/chat.py` 与 `services/agent.py` 增加 `session_factory` 参数：生产默认 `SessionLocal`，测试注入 SQLite 会话工厂，业务行为不变
- 离线用例覆盖：闲聊走 router_model 且写缓存、查账走 llm_model 且工具结果回灌、写操作清缓存、重复记账判重、报告 read_skill → query_expenses、LLM 失败写入 error 记录
- 测试用 SQLite 内存库：`Vector` 列可读写，但 `<=>` 不可用，缓存命中路径用 `monkeypatch` 声明未命中
- 在线评测用例存放在 `test/golden_set.json`（真实日志导出 + 人工标注），由 `test_intent_eval.py` 读取；有未标注的 `expected` 会直接失败
- 单独统计「业务 → 闲聊」危险误判，必须为 0；换模型或改提示词后必须重跑
- ⚠️ 当前候选集来自自己测试时的输入，且标注时见过 `suggested`，只能当回归集，不能当盲测集

### 3.9 可观测性（`scripts/metrics_report.py`）

- 从 `request_log` 汇总：请求量、单次调用延迟分位（P50/P95）、端到端延迟、缓存命中率、按模型成本、按天趋势
- 依赖 PostgreSQL 的 `percentile_cont`，本地需先起 SSH 隧道
- 端到端延迟用同 `request_id` 的 `SUM(total_ms)` 近似：日志在 `finally` 里批量插入，`created_at` 时间差不可用
- `cache_hit` 行不参与延迟分位，否则它的整次请求耗时会拉高 P95
- 总览会提示缺少 intent 记录的历史请求，提醒跨版本比较延迟会失真
- 失败请求以 `call_type='error'` 入库，报表可统计错误率

### 3.10 前端聊天界面（`static/index.html`）

- 原生 HTML/CSS/JS 单文件，由 FastAPI 的 `/static` 托管，根路径重定向到页面
- 左侧会话列表（标题 + 时间）、右侧消息区、底部一体化输入框
- 发送走 `GET /chat/stream`，用 `fetch` + `ReadableStream` 手动解析 SSE；切换会话时用 `AbortController` 中止旧流
- 首条消息发出后调用 `PATCH /chat/conversations/{id}`，用前 20 个字自动命名会话
- SSE 的 `data` 帧改为 `json.dumps` 传输：保留换行且不会被 SSE 拆帧；`error` 帧仍是纯文本
- 前端内置极简 Markdown 渲染（标题 / 列表 / 表格 / 粗体 / 行内代码），所有文本先转义再套标签，避免 XSS
- 历史标题若是纯问号（早期用 curl 创建时的中文编码问题），前端兜底显示为「会话 id」

### 3.11 账目管理（`routers/expenses.py` + 前端「账目」页）

- `GET /expenses?conversation_id=&category=&date_from=&date_to=`：按会话列支出，新的在前
- 合计由服务端用 `Decimal` 计算，返回 `total` 与 `count`，避免前端浮点误差
- `DELETE /expenses/{id}`：成功 204，不存在 404
- `PATCH /expenses/{id}`：部分更新（`model_dump(exclude_unset=True)`），金额 `gt=0`，非法值返回 422
- 前端顶部「对话 / 账目」切换；账目页为表格，支持类别筛选、编辑弹窗、删除，切换会话自动刷新
- 测试：`test/test_expenses_api.py` 覆盖列表/合计/筛选、删除、修改部分字段、非法金额 422、404
- ⚠️ 删除和修改接口均无权限校验，任何 id 都可操作，等用户体系落地后必须收口

### 3.12 认证基础（`routers/auth.py` + `deps.py` + `services/auth.py`）

- `POST /auth/register`：用户名唯一，bcrypt 哈希，成功 201 并直接返回 token
- `POST /auth/login`：失败统一 401「用户名或密码错误」，不区分用户不存在与密码错误
- `GET /auth/me`：校验 token 并返回当前用户
- JWT：HS256，有效期 120 分钟；`JWT_SECRET` 必须由环境变量提供，缺失时登录直接报错，不写默认值
- `get_current_user` 依赖：`HTTPBearer(auto_error=False)`，无 token / token 无效 / 用户不存在统一 401
- 前端调用注意：`Authorization: Bearer <token>`；Swagger 会自动补前缀，Apifox/Postman 必须手写
- ⚠️ 现有聊天与账目接口尚未挂鉴权，数据仍无隔离（阶段 3 处理）

### 3.13 账本（`routers/ledgers.py` + `services/ledgers.py`）

- `ledgers` 表：`user_id` 外键 + 索引，删用户级联删账本
- 注册时用 `flush()` 在同一事务里创建「默认账本」，避免「有用户没账本」的中间态
- `GET / POST / PATCH / DELETE /ledgers` 全部依赖 `get_current_user`
- 归属校验放在服务层：不属于当前用户的账本返回 404 而非 403，避免泄露 id 是否存在
- 不允许删除最后一个账本（返回 400），防止用户陷入无账本可用的死状态
- ⚠️ 会话与账目已挂 `ledger_id`（阶段 3.4），账本删除的级联策略待定

### 3.14 数据归属改造（阶段 3.4）

- `conversations` 加 `user_id` / `ledger_id`，`expenses` 加 `ledger_id`；历史数据回填到首个用户与首个账本
- 账目查询维度从 `conversation_id` 改为 `ledger_id`：同一账本下跨会话共享账目，修复「换会话查不到旧账」
- `query_expense_tool` 改用 `ledger_id`；`add_expense_tool` 过渡期双写 `conversation_id` + `ledger_id`
- 记账判重从「同会话」升级为「同账本」，避免换会话重复记账
- `chat` / `expenses` 全部接口挂 `get_current_user`，会话按 `user_id + ledger_id` 过滤
- 越权统一返回 404，不泄露资源是否存在
- 迁移采用扩展-收缩：先加可空列并回填、代码双写，最后收紧约束并删除 `expenses.conversation_id`（**未执行**）
- 测试：31 passed，新增「无 token 401」「删别人账目 404」两条安全用例

### 3.15 前端鉴权（阶段 3.5）

- `static/index.html` 重写：登录 / 注册页、token 存 `localStorage`、刷新自动恢复
- 所有请求带 `Authorization: Bearer`，SSE 流式请求单独处理 token 与 401
- 401 统一自动登出并回到登录页
- 侧栏加账本下拉（默认选最早创建的账本）与新建账本入口
- 会话列表 / 账目列表全部按 `ledger_id` 过滤；账目表支持编辑与删除
- 踩坑：`routers/chat.py` 的 `event_stream` 调用漏传 `ledger_id`，导致 `prompt` 收到 `AsyncOpenAI` 对象，embedding 与入库双双报「not JSON serializable」；`chat_stream` 还漏了 `get_current_user`，已补
- 踩坑：`get_ledger` 参数顺序在 `chat` 与 `expenses` 两个路由里传反，导致账目页 404「未找到账本」——多参数同类型时一律用关键字传参

### 3.16 收紧迁移（阶段 3 收尾）

- 迁移 `1489acd85ca0`：`conversations.user_id/ledger_id` 与 `expenses.ledger_id` 改非空，删除 `expenses.conversation_id`
- `models` 同步：`Expense` 去掉 `conversation_id`，归属字段改 `Mapped[int]`
- `add_expense_tool` 去掉 `conversation_id` 参数与双写，测试辅助函数同步精简
- 坑：迁移先在本地执行了、代码还没改，一度处于「库比代码新」状态，期间记账/查账会因读取不存在的列而失败——正确顺序是「先改代码 → 停 app → 迁移 → 部署」
- 坑：迁移前用 `docker compose down` 把数据库也停了，SSH 隧道直接断连；正确做法是 `docker compose stop app`，保留 db

---

## 4. 关键设计决策（面试可讲）

1. **一次请求 ≠ 一次模型调用**：Agent 调工具就是 2 轮 LLM，成本必须按每次调用累加。
2. **token 口径**：`cached_token` 是 `prompt_token` 的子集，成本按“未命中 + 命中 + 输出”三段算。
3. **金额/日期必须走 SQL**：向量只用于“我说过什么”，不能保证精确事实。
4. **检索必须加时间维度**：语义相似 ≠ 事实正确。
5. **模型路由基于意图，不基于模型行为**：先分类再选模型，避免“便宜模型没调工具”被误判成闲聊。
6. **语义缓存只缓存闲聊**：业务答案依赖账目数据，不能缓存。
7. **写操作清缓存**：数据变了，旧答案必须失效，宁可少命中不可答错。
8. **便宜模型不带工具**：闲聊请求不传工具定义，prompt 从 800+ token 降到 200 左右，双重省钱。
9. **不确定时走贵模型**：分类器失败返回 `unknown`，按业务处理，安全优先。
10. **提示词负向约束要精确**：避免“不要调 search_memory”把该调的 `query_expenses` 也压掉。
11. **技能采用渐进式披露**：平时只放 `name + description`，命中时才 `read_skill` 读正文，避免提示词膨胀。
12. **技能是流程，不是工具**：工具是原子操作，技能负责多步骤顺序、输出模板和安全规则。

---

## 5. 踩过的坑（高价值）

| 现象 | 根因 | 解法 |
|---|---|---|
| 迁移执行后 LangGraph 表消失 | autogenerate 把 ORM 未定义的表当成待删除 | `env.py` 加 `include_object` 过滤 `checkpoint*` |
| `relation "checkpoints" does not exist` | 入口脚本漏调 `await saver.setup()` | 每个 saver 入口都调 setup（幂等） |
| MCP `Connection closed` | 子进程启动时 ImportError，父进程只看到管道断 | 手动 `import mcp_server` 看真实报错 |
| `langchain-mcp-adapters` 导入失败 | `mcp` 2.x 大版本重构 | 锁 `mcp[cli]>=1.13,<2` |
| psycopg 异步 `InterfaceError` | Windows 默认 ProactorEventLoop 不支持 | `WindowsSelectorEventLoopPolicy` |
| `KeyError: 'messages'`（LangGraph） | State 字段名写错，未声明字段被静默丢弃 | 排查先看 State 定义 |
| 去掉 `add_messages` 后 `AttributeError` | dict 不再转消息对象，节点返回变成覆盖 | 保留 `Annotated[list, add_messages]` |
| 流式输出“一下子出来” | 节点内部用非流式 `create()` | `stream=True` + `get_stream_writer()` |
| `import time` 冲突 | 和 `datetime.time` 重名 | `from time import perf_counter` |
| `round_usage` 一直是 None | 赋值写在 `if chunk.usage` 外面 | 放进判断内部 |
| TTFT 接近 0 | 首字时间记在内容判断外面 | 移进 `if delta.content` |
| 插入时报字段名错误 | ORM 列名单数，API 属性复数 | `prompt_token` vs `prompt_tokens` |
| `join(None)` 崩溃 | `or None` 放进了 join 里面 | 先 join 再 `or None` |
| B025 重复异常 | 注释掉 try 但留下 except | 删干净 |
| 报表成本全是 0 | 日志字典漏了 `model` 字段 | 每行必须记录实际模型 |
| 缓存永远不命中 | `cosine_similarity` 不存在、`save_cache` 少传 answer、ORM 位置参数 | 用 `cosine_distance`，关键字参数 |
| 便宜模型多轮里漏调工具 | 35b 在真实上下文里直接编造账目答案 | 改用意图分类做路由，业务请求走 qwen4-max |
| “你好”误调 `add_expense` | 历史账目把模型带偏 | 收紧工具描述 + 系统提示 |
| 业务答案被缓存 | 用“没调工具”当闲聊判断 | 缓存只看 `intent == "chat"` |
| 本地延迟虚高 | SSH 隧道放大 DB 往返 | 生产 DB 本地连接会低很多 |
| 报告技能不触发 | 意图分类把“出报告”判成 chat | `query` 分类加入报告/汇总/趋势；测试集加到 17 条 |
| 技能正文读不到 | Dockerfile 没复制 `skills/` | `COPY skills ./skills` |
| 业务请求误报告警 | 告警写在 `used_tools` 循环内 | 移到循环外 |
| 报告查不到旧账 | `expenses` 按 `conversation_id` 隔离 | 新会话是新账本；需要用户/账本 id |
| `read_skill` 路径穿越 | 直接把 name 拼进路径 | 目录名白名单校验 |
| 会话标题显示成 `???` | 早期用 curl 在 PowerShell 创建，中文编码不一致 | 前端兜底显示 + 首条消息自动命名 |
| 报告回答挤成一行 | SSE 发送前把 `\n` 替换成空格 | `data` 帧改为 JSON 编码传输 |
| 前端切会话后旧回答串台 | 旧流未被中止 | 发送前 `AbortController.abort()`，并校验 currentId |
| PATCH 账本总返回 404 | service 与调用处参数顺序不一致，位置传参静默错位 | 多参数用关键字传参，签名顺序与同类函数保持一致 |

---

## 6. 当前状态

> ✅ **阶段 3（数据归属）已完成**
>
> - 3.4 后端改造 + 测试（31 passed）、3.5 前端鉴权（登录 / token / 账本选择器）、3.6 收紧迁移全部落地
> - 线上已部署并验证：登录、记账、查账、多账本隔离均正常
> - 剩余可选项：路由层集成测试、HTTPS、登录限流、改掉 admin 弱密码

- ✅ 线上部署完成，意图路由 + 三业务工具 + read_skill 可用
- ✅ 成本核算、语义缓存、模型路由均已验证
- ✅ 意图分类器 17/17，危险误判 0
- ✅ 闲聊成本约 0.02 分/次，业务请求约 1.1~1.4 分/次
- ✅ Skills 最小实现：monthly-expense-report 已跑通
- ✅ 测试体系：离线集成测试 6 条（零成本、秒级）+ 在线意图评测 25 条（按需手动跑）
- ✅ 前端聊天界面：会话列表、流式渲染、自动命名、Markdown 展示
- ✅ 账目管理：列表、类别筛选、编辑、删除，接口有测试覆盖
- ✅ 认证基础：注册 / 登录 / JWT / 当前用户，`users` 表已迁移
- ✅ 账本：注册送默认账本，增删改查按用户隔离
- ✅ 数据归属：会话 / 账目按 `user_id` + `ledger_id` 隔离，接口全部鉴权
- ⚠️ 报告请求约 2.9 分/次，3 轮 qwen4-max
- ⚠️ 本地直连生产库（同一套数据）
- ⚠️ 测试数据污染：会话 14~20 有测试消息和账目
- ⚠️ 累计报表混有路由上线前的旧数据，分类平均被稀释

### 当前短板（2026-12-14 更新）

| 项 | 影响 |
|---|---|
| HTTP 明文 | 公网可访问，密码与 token 明文传输 |
| admin 弱密码 | 公网可达 + 123456，需更换 |
| 无登录限流 | 可无限次尝试密码 |
| 路由层无集成测试 | `chat_stream` 的参数错位与漏鉴权靠人工发现 |
| 单文件前端 | `index.html` 已偏大，改造成本上升 |
| 工具定义占 prompt 大头 | 影响业务请求成本与首字延迟 |
| 语义缓存命中率低 | 0.95 阈值下换说法几乎不命中 |
| legacy 14 条记录 | 无 request_id/model，无法计价 |
| 语义缓存无清理任务 | 过期行不会物理删除 |
| 业务请求占 99% 成本 | 优化空间在业务侧，但风险更高 |

---

## 7. 下一步计划

### 项目状态：阶段 3 已收口，转入维护

- 功能闭环：注册登录、多账本、记账、查账、报告、账目管理、前端、线上部署
- 后续只做「顺手优化」（见下），**不再作为学习主线**

### 主线：阶段二学习（RAG 系统工程）

教程：`E:\PythonWorkSpace\AI应用开发进阶教程-第二阶段.md`

> 阶段二学习在独立项目 `E:\PythonWorkSpace\projects\kb-rag` 进行，详细进度见该目录下 `HANDOFF.md`。

| 步骤 | 内容 | 状态 |
|---|---|---|
| 第 7 步 | RAG 数据侧：文档解析与切分 | ✅ 完成（kb-rag） |
| 第 8 步 | RAG 检索侧：混合检索 + rerank | 🔄 进行中（kb-rag） |
| 第 9 步 | 可信回答：引用与拒答 | ⬜ |
| 第 10 步 | RAG 评测：三层指标 | ⬜ |
| 第 11 步 | Agent 进阶：LangGraph 高级特性 | ⬜ |
| 第 12 步 | 工程化与成本 | ⬜ |
| 收口 | 个人知识库问答 Agent（新项目） | ⬜ |

### 顺手优化（不专门做，动到相关代码时一起改）

1. HTTPS + 登录限流
2. 更换 admin 弱密码
3. 路由层集成测试（`chat_stream` / SSE）
4. 前端拆分
5. 工具定义瘦身
6. 语义缓存过期清理
7. 报表加时间过滤，做干净的路由前后 A/B

---

## 8. 常用命令

```powershell
cd e:\PythonWorkSpace\projects\my-first-api

# 启动本地服务
uv run uvicorn my_first_api.main:app --reload

# 迁移
uv run alembic revision --autogenerate -m "说明"
uv run alembic upgrade 上一个版本:head --sql   # 先预览 SQL
uv run alembic upgrade head
uv run alembic current

# 代码检查
uv run ruff check src

# 离线测试（零成本，每次改代码都跑）
uv run pytest -q

# 在线评测（真调模型，换模型/改提示词后跑）
$env:RUN_LLM_TESTS="1"; uv run pytest -q test/test_intent_eval.py -s

# 成本报表
uv run python scripts/cost_report.py

# 技能测试（先启动服务）
# 新建会话发：帮我出这个月的消费报告

# 模型路由 / 质量对比
uv run python scripts/demo_model_route.py
uv run python scripts/demo_model_quality.py

# 提交并推送到两个远程（默认分支是 master）
git add -A
git commit -m "说明"
git push origin master
git push gitee master

# SSH 隧道
ssh -L 15432:127.0.0.1:5432 -o ServerAliveInterval=30 -o ServerAliveCountMax=3 用户@服务器

# 服务器部署
cd ~/my-first-api && git pull gitee master && docker compose up -d --build

# 看日志
docker compose logs -f --tail=100 app
docker compose logs --tail=300 app | grep -E "第[0-9]+轮|首字|ERROR"
```

常用 SQL：

```sql
-- 某个会话的调用明细
SELECT request_id, round_no, call_type, model, tool_names,
       prompt_token, completion_token, cached_token, total_ms
FROM request_log
WHERE conversation_id = 你的会话id
ORDER BY id DESC
LIMIT 20;

-- 某个会话的语义缓存
SELECT id, conversation_id, query, hit_count, created_at
FROM semantic_cache
WHERE conversation_id = 你的会话id;

-- 清空语义缓存
DELETE FROM semantic_cache;
```

---

## 9. 新对话怎么开始

把本文档发给 AI，然后说：

> 这是我的项目交接文档，请先读一遍。项目已经收口，我接下来要进入阶段二学习，
> 教程在 `E:\PythonWorkSpace\AI应用开发进阶教程-第二阶段.md`，从第 7 步 RAG 数据侧开始。

如果只是想顺手优化项目：

> 读一下交接文档，帮我把路由层集成测试补上。

如果服务起不来，先检查：

1. SSH 隧道是否在监听 `127.0.0.1:15432`
2. 服务器上的 PostgreSQL 容器是否 `Up`
3. `uv run alembic current` 是否是最新 head

---

## 10. 教学偏好（重要）

- **先讲原理，再动手**；不要一上来给操作步骤
- 代码由自己敲，AI 只讲“改哪个文件、哪一行、改成什么、为什么”
- 卡住时优先自己查文档 / 打印原始响应，再问
- 每个结论要有数据支撑（评测分数、成本、延迟）
