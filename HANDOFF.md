# 项目交接文档

> 更新时间：2026-12-04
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

## 2. 学习进度：9.5 / 12 步

| 步骤 | 状态 | 产出 |
|---|---|---|
| 1~6 工程基础 | ✅ | uv / 类型注解 / FastAPI / SQLAlchemy / Alembic / Docker / CI / 双仓部署 |
| 7 LLM 基础 | ✅ | 通义千问调用、结构化抽取（json_object + Pydantic + 重试） |
| 8 RAG 全链路 | ✅ | text-embedding-v3、pgvector、SSE 流式、usage 统计、prompt 瘦身 |
| 9 评测与可观测 | ✅ | Recall@K / MRR 评测集、K 值 A/B、request_log 表 |
| 10 Agent 与编排 | ✅ 核心达标 | 手写 ReAct + LangGraph 六项能力 + MCP |
| 11 性能与成本 | ⬜ 下一步 | 见第 7 节 |
| 12 微调与多模态 | ⬜ 可选 | 建议只读概念，不动手 |

---

## 3. 项目现有能力

### 3.1 聊天问答
- SSE 流式接口：`GET /chat/stream?conversation_id=X&message=Y`
- 最近 10 条历史 + 按需检索
- `request_log` 记录 prompt_token / completion_token / ttft_ms / total_ms

### 3.2 Agent 三工具（`services/agent.py`）
| 工具 | 用途 | 实现 |
|---|---|---|
| `search_memory` | 回忆聊天原话 | pgvector 相似度 + 日期过滤 |
| `query_expenses` | 查精确账目 | SQL + 汇总 |
| `add_expense` | 记账 | SQL 写入 + 判重 |

意图判断方式：**LLM function calling（`tool_choice="auto"`）+ 工具描述**，代码只做执行分发。

### 3.3 数据表
- `items` / `conversations` / `messages`（含 1024 维 embedding）/ `request_log`
- `expenses`（amount Numeric(10,2) / spent_at Date / category / note / conversation_id）
- `checkpoints` 系列（LangGraph 自管，不归 Alembic）

### 3.4 学习用 demo（`scripts/`）
- `demo_langgraph.py`：State / 条件边 / 回环 / MemorySaver / 流式
- `demo_interrupt.py`：interrupt 内存版
- `demo_interrupt_pg.py`：interrupt 跨进程（start / show / resume）
- `demo_langgraph_mcp.py`：LangGraph 通过 MCP 协议调工具
- `mcp_server.py`：把 search_memory 暴露成 MCP server
- `demo_expense_query.py` / `demo_dedup_expense.py`：查询与判重验证

---

## 4. 关键设计决策（面试可讲）

1. **Agent 按需检索替代固定全量检索**：闲聊不再白烧 token，验证过“你好”不触发工具。
2. **语义检索解决不了精确查询**：金额/日期必须走 SQL，向量只用于“我说过什么”。
3. **检索必须加时间维度**：语义相似 ≠ 事实正确（“昨天”捞到 5 天前的记录）。
4. **system prompt 每次请求动态注入日期**，时区固定 `Asia/Shanghai`（容器默认 UTC）。
5. **重复记账判重**：会话 + 日期 + 金额 + 类别四要素，宁可少记不可重记。
6. **金额用 Numeric 不用 float**，float 转 Decimal 经 `str` 中转。
7. **LangGraph 与线上手写版完全独立**：不替换生产代码，等有真实需求再换。

---

## 5. 踩过的坑（高价值）

| 现象 | 根因 | 解法 |
|---|---|---|
| 迁移执行后 LangGraph 表消失 | autogenerate 把 ORM 未定义的表当成待删除 | `env.py` 加 `include_object` 过滤 `checkpoint*` |
| `relation "checkpoints" does not exist` | 入口脚本漏调 `await saver.setup()` | 每个 saver 入口都调 setup（幂等） |
| MCP `Connection closed` | 子进程启动时 ImportError，父进程只看到管道断 | 手动 `import mcp_server` 看真实报错 |
| `langchain-mcp-adapters` 导入失败 | `mcp` 2.x 大版本重构，接口变动 | 锁 `mcp[cli]>=1.13,<2` |
| psycopg 异步 `InterfaceError` | Windows 默认 ProactorEventLoop 不支持 | `WindowsSelectorEventLoopPolicy` |
| `KeyError: 'messages'`（LangGraph） | State 字段名写错，未声明字段被静默丢弃 | 排查先看 State 定义 |
| 改成 `list[dict]` 后 `AttributeError` | 去掉 `add_messages` 后 dict 不再转消息对象，且节点返回变成覆盖 | 保留 `Annotated[list, add_messages]` |
| 流式输出“一下子出来” | 节点内部用非流式 `create()` | `stream=True` + `get_stream_writer()` + `stream_mode="custom"` |
| 模型反复换词重试 | 工具返回“没找到”被理解为关键词不当 | 返回事实描述“已检索完毕，不是关键词问题” |
| `logger.info` 不打印 | 脚本未配置 logging，默认 WARNING | `basicConfig` 或单独设置模块级别 |
| 数据库超时后模型继续重试 | 基础设施异常被当成查询失败 | 返回“服务暂不可用，请勿重试” |

---

## 6. 当前状态

- ✅ 线上部署完成，三工具路由可用
- ✅ 本地可验证：记账 → 查回 → 判重
- ⚠️ 测试数据污染：会话 3 有大量重复测试消息，影响检索质量
- ⚠️ 本地直连生产库（同一套数据）

### 已知短板
| 项 | 影响 |
|---|---|
| 没有前端 | 只能拼 URL 用 |
| 没有用户隔离 | 所有人共用 conversation_id |
| 不能改/删账目 | 记错只能改库 |
| 类别不固定 | “买菜”可能归到餐饮或购物 |
| 无统计 | 不能查月度、占比、趋势 |
| 历史无限增长 | 长会话 token 持续膨胀 |

---

## 7. 下一步计划（第 11 步：性能与成本）

| 顺序 | 任务 | 产出 | 预估 |
|---|---|---|---|
| 1 | **成本核算**：读 `request_log` 算 token 成本，分闲聊/查询/回忆三类 | 真实成本数字 | 半天 |
| 2 | **语义缓存**：pgvector 建 `semantic_cache` 表，相似度 >0.95 命中直接返回（写操作不缓存） | 命中率 + 延迟下降数据 | 1 天 |
| 3 | **模型路由**：闲聊走 qwen-turbo，复杂走 qwen-max | 两档比例 + 成本节省 | 半天 |
| 4 | **Ollama 本地模型**（可选）：拉 qwen2.5:3b 对比工具调用准确率 | “为什么不自部署”的结论 | 1 天 |
| 5 | 第 12 步 | 只读概念，不动手 | 1 小时 |

### 第 11 步之后可选的优化
- 前端聊天界面（HTML + fetch 流式）
- 用户体系与账本隔离
- 账目修改/删除工具
- 月度统计与报表
- LangGraph 版接入写入工具 + interrupt 确认

---

## 8. 常用命令

```powershell
cd e:\PythonWorkSpace\projects\my-first-api

# 启动本地服务
uv run uvicorn my_first_api.main:app --reload

# 迁移
uv run alembic revision --autogenerate -m "说明"
uv run alembic upgrade head --sql    # 先预览 SQL
uv run alembic upgrade head

# 代码检查
uv run ruff check src

# SSH 隧道
ssh -L 15432:127.0.0.1:5432 -o ServerAliveInterval=30 -o ServerAliveCountMax=3 用户@服务器

# 服务器部署
cd ~/my-first-api && git pull gitee main && docker compose up -d --build

# 看日志
docker compose logs -f --tail=100 app
docker compose logs --tail=300 app | grep -E "第[0-9]+轮|首字|ERROR"
```

---

## 9. 新对话怎么开始

把本文档发给 AI，然后说：

> 这是我的项目交接文档，请先读一遍。我接下来想做第 11 步的成本核算。

或：

> 读一下交接文档，帮我继续优化记账助手，优先补前端。

---

## 10. 教学偏好（重要）

- **先讲原理，再动手**；不要一上来给操作步骤
- 代码由自己敲，AI 只讲“改哪个文件、哪一行、改成什么、为什么”
- 卡住时优先自己查文档 / 打印原始响应，再问
- 每个结论要有数据支撑（评测分数、成本、延迟）
