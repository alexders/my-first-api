# 记账助手

> 会自己判断意图、按成本选择模型、能用 SQL 准确回答账目问题的 AI 记账助手。

## 演示

[▶ 查看 60 秒演示视频](docs/demo.mp4)

展示：新建会话 → 自然语言记账 → 生成月度报告（Markdown 表格）→ 切换历史会话

> 视频录制于引入认证之前，界面以当前版本为准（已支持注册登录与多账本切换）。

## 核心功能

- **自然语言记账**：说「昨天午饭花了 32」即记一笔，同一天同金额同类别自动判重
- **精确查账**：按日期范围、类别查询支出与合计，金额由数据库计算，不靠模型心算
- **回忆原话**：找回之前说过的内容，按时间范围过滤
- **月度报告**：读取技能模板后按步骤执行，先查数据再生成分类统计与趋势
- **注册登录**：bcrypt 存储密码哈希，JWT 签发访问令牌，接口全量鉴权
- **多账本**：一个用户可建多个账本（如「生活」「旅行」），账目按账本隔离、跨会话共享

## 技术亮点

### 1. 意图分类 + 模型级联

先用独立分类器判断意图（`chat` / `query` / `write` / `recall`），再决定怎么处理：

| 意图 | 模型 | 是否带工具 |
|---|---|---|
| 闲聊 | 轻量模型 | 否 |
| 查账 / 记账 / 回忆 / 报告 | 业务模型 | 是 |

闲聊请求不传工具定义，prompt 从 800+ token 降到 200 左右，单次成本约 0.02 分。

### 2. 语义缓存

用 pgvector 做会话内语义缓存：相似度高于 0.95 直接复用答案。

- 只缓存闲聊，业务答案依赖账目数据，绝不缓存
- 发生写操作（记账）立即清空当前会话缓存
- 缓存 TTL 60 分钟

### 3. 结构化查询优先于向量检索

金额、日期、类别这类精确事实一律走 SQL；向量检索只用于「我之前说过什么」这种模糊回忆。

模型无法通过向量相似度“估”出一个错误金额——查不到就说查不到。

### 4. 技能（Skills）渐进式加载

技能以 `skills/<name>/SKILL.md` 存放，系统提示只注入名称和描述（约 50~100 token），命中后才读取正文。

首个技能 `monthly-expense-report` 定义月度报告的完整执行流程与输出模板。

### 5. 可观测性

每次模型调用写入 `request_log`（request_id、轮次、模型、工具名、token、耗时），并提供指标报表：

```bash
uv run python scripts/metrics_report.py --days 7
```

输出延迟分位（P50/P95）、端到端耗时、缓存命中率、按模型成本、按天趋势、错误率。

### 6. 测试与评测

- **离线集成测试**：用 Fake LLM 替换真实调用，覆盖路由、工具回灌、缓存写入/清空、判重、技能加载、失败记录
- **在线评测**：25 条人工标注的意图样本，单独统计「业务意图被判成闲聊」的危险误判
- **CI**：每次 push 自动执行 ruff 检查与全部离线测试

### 7. 认证与数据隔离

- 注册即送一个「默认账本」，密码用 bcrypt 哈希存储，登录签发 2 小时有效的 JWT
- 所有聊天与账目接口挂 `get_current_user`，会话按 `user_id + ledger_id` 过滤
- 越权访问统一返回 404，不泄露资源是否存在
- 数据模型：`用户 → 账本 → 会话 / 账目`，账目只属于账本，同一账本下跨会话共享

## 架构

```mermaid
flowchart LR
    U[用户] --> AUTH[注册 / 登录 JWT]
    AUTH --> API[FastAPI]
    API --> LEDGER[账本归属校验]
    LEDGER --> IC[意图分类]
    IC -->|闲聊| R[轻量模型]
    IC -->|业务| M[业务模型]
    M --> T1[query_expenses]
    M --> T2[add_expense]
    M --> T3[search_memory]
    M --> T4[read_skill]
    API --> DB[(PostgreSQL + pgvector)]
    API --> LOG[(request_log)]
    LOG --> RPT[metrics_report]
```

## 快速开始

```bash
git clone <仓库地址>
cd my-first-api

cp .env.example .env        # 填入 LLM_API_KEY，确认 DATABASE_URL 指向可用的 PostgreSQL
uv sync

# 启动 PostgreSQL（需 pgvector 扩展，端口与 DATABASE_URL 保持一致）
docker compose up -d

# 对齐表结构
uv run alembic upgrade head

# 启动服务
uv run uvicorn my_first_api.main:app --reload
```

注册、创建会话并提问：

```bash
# 1. 注册，拿到 token（注册时自动创建默认账本）
TOKEN=$(curl -s -X POST http://127.0.0.1:8000/auth/register \
  -H "Content-Type: application/json" \
  -d '{"username":"demo","password":"123456"}' \
  | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")

# 2. 查看账本，确认 ledger_id
curl -s http://127.0.0.1:8000/ledgers -H "Authorization: Bearer $TOKEN"

# 3. 在账本下创建会话
curl -X POST "http://127.0.0.1:8000/chat/conversations?ledger_id=1" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -d '{"title":"demo"}'

# 4. 流式提问
curl -N "http://127.0.0.1:8000/chat/stream?conversation_id=1&message=昨天午饭多少钱" \
  -H "Authorization: Bearer $TOKEN"
```

## 关键指标

均为个人环境实测，仅作量级参考：

| 指标 | 数值 | 说明 |
|---|---|---|
| 闲聊请求成本 | 约 0.02 分/次 | 路由到轻量模型 |
| 业务请求成本 | 约 1.2 分/次 | 含工具调用的多轮调用 |
| 精确重复提问 | 4.1s → 2.25s | 语义缓存命中 |
| 意图分类准确率 | 25/25 | 自建评测集，危险误判 0 |
| 离线测试 | 31 条 / 约 5 秒 | 零成本，CI 每次执行 |

## 测试

```bash
# 离线集成测试（零成本）
uv run pytest -q

# 在线评测（真实调用模型）
$env:RUN_LLM_TESTS="1"; uv run pytest -q test/test_intent_eval.py -s
```

## 项目结构

```
src/my_first_api/
├── routers/          # chat / expenses / auth / ledgers / items ...
├── deps.py           # get_current_user：解析并校验 JWT
├── services/
│   ├── chat.py       # 请求编排：意图 → 缓存 → Agent → 落库
│   ├── agent.py      # 流式 ReAct 循环与工具定义
│   ├── intent.py     # 意图分类器
│   ├── auth.py       # 密码哈希与 JWT 签发/校验
│   ├── ledgers.py    # 账本 CRUD（按用户隔离）
│   ├── semantic_cache.py
│   ├── skills.py
│   ├── expenses.py
│   └── embedding.py
├── models.py         # User / Ledger / Conversation / Message / Expense / RequestLog
└── config.py
static/               # 单页前端（登录、聊天、账目）
skills/               # 技能定义（SKILL.md）
test/                 # 离线测试 + 在线评测集
scripts/              # 成本报表、指标报表、评测导出
```

## Roadmap

- [x] 前端聊天界面（流式渲染、会话列表、自动命名、Markdown）
- [x] 注册登录（bcrypt + JWT）与多账本隔离
- [x] 账目列表 / 筛选 / 修改 / 删除
- [ ] HTTPS 与登录限流
- [ ] 路由层集成测试
