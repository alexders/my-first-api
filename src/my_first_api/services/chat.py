"""聊天相关的业务逻辑：当前用假数据模拟模型流式输出。

以后接真模型时，只改这一层，路由层不用动。
"""

import json
import logging
import time
import uuid
from collections.abc import AsyncGenerator, Callable
from datetime import datetime
from zoneinfo import ZoneInfo

from openai import AsyncOpenAI
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..config import get_settings
from ..db import SessionLocal
from ..llm import get_llm_client
from ..models import Conversation, Message, RequestLog
from ..schemas import ConversationCreate
from .agent import agent_stream
from .embedding import EMBED_MODEL, embed_text
from .intent import classify_intent
from .semantic_cache import (
    clear_conversation_cache,
    find_cached_answer,
    mark_hit,
    save_cache,
)
from .skills import list_skills

logger = logging.getLogger(__name__)
settings = get_settings()
SYSTEM_PROMPT = (
    "你是一个简洁的中文助手，回答控制在 100 字以内。"
    "不要因为历史消息里出现过账目就重复记账；"
    "只有用户当前消息明确要求记账时才调用 add_expense。"
    "你没有日历或日程工具，无法查看、创建或修改日程；"
    "用户让你安排时间、做计划或给建议时，直接回答或追问信息，不要调用 search_memory。"
)
# 容器默认时区是 UTC，必须显式指定，否则早上 8 点前算出来的"今天"是昨天
TZ = ZoneInfo("Asia/Shanghai")
WEEKDAYS = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")


def load_history(
    db: Session,
    conversation_id: int,
    limit: int = 20,
    include_skills: bool = True,
) -> list[dict]:
    """取最近 limit 条消息，按时间正序，转成 API 需要的格式。"""
    now = datetime.now(TZ)
    skill_section = ""
    if include_skills:
        skills = list_skills()
        skill_lines = "\n".join(f"- {s['name']}: {s['description']}" for s in skills)
        if skill_lines:
            skill_section = (
                f"可用技能：\n{skill_lines}\n"
                "涉及月度报告、分类统计、趋势对比时，"
                "先调用 read_skill 读取对应技能，再按技能步骤执行。"
            )
    system = (
        f"{SYSTEM_PROMPT}\n今天是 {now:%Y-%m-%d} {WEEKDAYS[now.weekday()]}。"
        f"{skill_section}"
    )
    stmt = (
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id.desc())
        .limit(limit)
    )
    rows = list(db.scalars(stmt).all())
    rows.reverse()
    return [
        {"role": "system", "content": system},
        *({"role": m.role, "content": m.content} for m in rows),
    ]


async def llm_stream(
    messages: list[dict],
    client: AsyncOpenAI | None = None,
    usage_holder: dict | None = None,
) -> AsyncGenerator[str, None]:
    """调用模型，逐块吐出增量文本。传入 usage_holder 可回填 token 用量"""
    client = client or get_llm_client()
    stream = await client.chat.completions.create(
        model=settings.llm_model,
        messages=messages,
        temperature=0.7,
        max_tokens=800,
        stream=True,
        stream_options={"include_usage": True},
    )
    # 先取 usage，再判断 choices —— 顺序不能反
    async for chunk in stream:
        if chunk.usage and usage_holder is not None:
            usage_holder["usage"] = chunk.usage
        if not chunk.choices:
            continue
        piece = chunk.choices[0].delta.content
        if piece:
            yield piece


def save_message(
    db: Session,
    conversation_id: int,
    role: str,
    content: str,
    embedding: list[float] | None = None,
) -> Message:
    """存一条消息。role 只能是 user / assistant。"""
    message = Message(
        conversation_id=conversation_id,
        role=role,
        content=content,
        embedding=embedding,
    )
    db.add(message)
    db.commit()
    db.refresh(message)
    return message


def _build_embedding_log(
    request_id: str, conversation_id: int, usage_holder: dict, elapsed_ms: float
) -> dict | None:
    """把一次 embedding 调用组装成 request_log 的一行。没拿到 usage 就不记。"""
    usage = usage_holder.get("usage")
    if not usage:
        return None
    return {
        "request_id": request_id,
        "conversation_id": conversation_id,
        "round_no": None,
        "call_type": "embedding",
        "model": EMBED_MODEL,
        "tool_names": None,
        "prompt_token": usage.prompt_tokens,
        "completion_token": 0,
        "cached_token": 0,
        "ttft_ms": None,
        "total_ms": round(elapsed_ms),
    }


def _build_intent_log(
    request_id: str,
    conversation_id: int,
    usage_holder: dict,
    elapsed_ms: float,
) -> dict | None:
    usage = usage_holder.get("usage")
    if not usage:
        return None
    return {
        "request_id": request_id,
        "conversation_id": conversation_id,
        "round_no": None,
        "call_type": "intent",
        "model": settings.router_model,
        "tool_names": None,
        "prompt_token": usage.prompt_tokens,
        "completion_token": usage.completion_tokens,
        "cached_token": 0,
        "ttft_ms": None,
        "total_ms": round(elapsed_ms),
    }


def _build_error_log(
    request_id: str, conversation_id: int, request_started: float
) -> dict:
    """记录一次失败的请求，便于统计错误率。"""
    return {
        "request_id": request_id,
        "conversation_id": conversation_id,
        "round_no": None,
        "call_type": "error",
        "model": None,
        "tool_names": None,
        "prompt_token": 0,
        "completion_token": 0,
        "cached_token": 0,
        "ttft_ms": None,
        "total_ms": round((time.perf_counter() - request_started) * 1000),
    }


async def event_stream(
    conversation_id: int,
    ledger_id: int,
    prompt: str,
    client: AsyncOpenAI | None = None,
    session_factory: Callable[[], Session] = SessionLocal,
) -> AsyncGenerator[str, None]:
    """流式输出，同时把这一轮的问答存进数据库。"""
    request_started = time.perf_counter()
    started = request_started
    client = client or get_llm_client()
    db = session_factory()
    request_id = str(uuid.uuid4())
    call_logs: list[dict] = []
    try:
        # ── 阶段 1：准备上下文（失败就无法开口）──
        try:
            prompt_usage: dict = {}
            embed_started = time.perf_counter()

            prompt_vec = await embed_text(prompt, client, prompt_usage)
            row = _build_embedding_log(
                request_id,
                conversation_id,
                prompt_usage,
                (time.perf_counter() - embed_started) * 1000,
            )
            intent_usage: dict = {}
            intent_started = time.perf_counter()
            intent = await classify_intent(prompt, client, intent_usage)
            row = _build_intent_log(
                request_id,
                conversation_id,
                intent_usage,
                (time.perf_counter() - intent_started) * 1000,
            )
            if row:
                call_logs.append(row)
            # 先检索（此时当前消息还没入库，不会检索到自己）
            # hits = (
            #     retrieve_similar(db, prompt_vec, conversation_id, 5)
            #     if prompt_vec
            #     else []
            # )
            cache_row = None
            if intent == "chat" and prompt_vec:
                try:
                    cache_row = find_cached_answer(db, conversation_id, prompt_vec)
                except Exception:
                    logger.exception("查询语义缓存失败，继续正常流程")
            user_msg = save_message(db, conversation_id, "user", prompt, prompt_vec)
            history = load_history(
                db, conversation_id, 10, include_skills=intent != "chat"
            )
        except Exception:
            logger.exception("准备对话上下文失败")
            db.rollback()
            call_logs.append(_build_error_log(request_id, conversation_id, request_started))
            yield "event: error\ndata: 服务准备失败，请重试\n\n"
            return

        # if hits:
        #     context = "\n".join(f"- {m.content}" for m in hits)
        #     history[0]["content"] += f"\n\n可能相关的历史记录：\n{context}"
        #     logger.info("检索到 %d 条：%s", len(hits), [m.id for m in hits])
        #     logger.info(f"拼接的prompt{history[0]['content']}")
        # ── 缓存命中：不调用模型 ──
        if cache_row is not None:
            reply = cache_row.answer
            try:
                reply_usage: dict = {}
                reply_start = time.perf_counter()
                reply_vec = await embed_text(reply, client, reply_usage)
                row = _build_embedding_log(
                    request_id,
                    conversation_id,
                    reply_usage,
                    (time.perf_counter() - reply_start) * 1000,
                )
                if row:
                    call_logs.append(row)
                save_message(db, conversation_id, "assistant", reply, reply_vec)
            except Exception:
                logger.exception("保存缓存回答失败")
                db.rollback()
                call_logs.append(
                    _build_error_log(request_id, conversation_id, request_started)
                )
                yield "event: error\ndata: 回答已生成但保存失败\n\n"
                return
            try:
                mark_hit(db, cache_row)
            except Exception:
                logger.exception("更新缓存命中次数失败")
                db.rollback()

            total_ms = (time.perf_counter() - started) * 1000
            call_logs.append(
                {
                    "request_id": request_id,
                    "conversation_id": conversation_id,
                    "round_no": None,
                    "call_type": "cache_hit",
                    "model": "cache",
                    "tool_names": None,
                    "prompt_token": 0,
                    "completion_token": 0,
                    "cached_token": 0,
                    "ttft_ms": 0,
                    "total_ms": round(total_ms),
                }
            )
            logger.info("会话 %s 命中语义缓存，跳过模型调用", conversation_id)
            yield f"data: {json.dumps(reply, ensure_ascii=False)}\n\n"
            yield "event: done\ndata: [DONE]\n\n"
            return

        # ── 阶段 2：流式生成 ──
        pieces: list[str] = []
        usage_holder: dict = {}
        started = time.perf_counter()
        first_token_at: float | None = None
        use_tools = intent != "chat"
        model = settings.llm_model if use_tools else settings.router_model
        try:
            # async for piece in llm_stream(history, client, usage_holder):
            async for piece in agent_stream(
                history,
                conversation_id=conversation_id,
                ledger_id=ledger_id,
                exclude_id=user_msg.id,
                client=client,
                usage_holder=usage_holder,
                request_id=request_id,
                call_logs=call_logs,
                model=model,
                use_tools=use_tools,
                session_factory=session_factory,
            ):
                if first_token_at is None:
                    first_token_at = time.perf_counter()
                pieces.append(piece)
                # JSON 编码后在单行内传输：既保留换行，又不会被 SSE 拆帧
                yield f"data: {json.dumps(piece, ensure_ascii=False)}\n\n"
        except Exception:
            logger.exception("调用模型失败")
            call_logs.append(_build_error_log(request_id, conversation_id, request_started))
            yield "event: error\ndata: 模型调用失败\n\n"
            return
        total_ms = (time.perf_counter() - started) * 1000
        ttft_ms = (first_token_at - started) * 1000 if first_token_at else None

        usage = usage_holder.get("usage")
        if usage:
            logger.info(
                "会话 %s 首字 %.0fms / 总耗时 %.0fms / 输入 %d / 输出 %d token",
                conversation_id,
                ttft_ms or 0,
                total_ms,
                usage.prompt_tokens,
                usage.completion_tokens,
            )
        # ── 阶段 3：落库 ──
        reply = "".join(pieces)
        try:
            reply_usage: dict = {}
            reply_start = time.perf_counter()
            reply_vec = await embed_text(reply, client, reply_usage)
            row = _build_embedding_log(
                request_id,
                conversation_id,
                reply_usage,
                (time.perf_counter() - reply_start) * 1000,
            )
            if row:
                call_logs.append(row)
            save_message(db, conversation_id, "assistant", reply, reply_vec)
            # ── 维护语义缓存 ──
            used_tools: set[str] = set()
            for log in call_logs:
                if (
                    log.get("call_type") == "llm_tool"
                    and log.get("tool_names") is not None
                ):
                    used_tools.update(
                        t.strip() for t in log["tool_names"].split(",") if t.strip()
                    )
            if intent != "chat" and not used_tools:
                logger.warning(
                    "业务意图但未调用工具：intent=%s message=%s", intent, prompt
                )
            try:
                if "add_expense" in used_tools:
                    cleared = clear_conversation_cache(db, conversation_id)
                    logger.info(
                        "会话 %s 发生写操作，清空缓存 %d 条", conversation_id, cleared
                    )
                elif intent == "chat" and not used_tools and prompt_vec:
                    save_cache(db, conversation_id, prompt, prompt_vec, reply)
                    logger.info("会话 %s 写入语义缓存", conversation_id)
            except Exception:
                logger.exception("维护语义缓存失败")
                db.rollback()
        except Exception:
            logger.exception("保存回复失败")
            db.rollback()
            call_logs.append(_build_error_log(request_id, conversation_id, request_started))
            yield "event: error\ndata: 回答已生成但保存失败\n\n"
            return
        # # ── 阶段 4：记录指标 ──
        # try:
        #     db.add(
        #         RequestLog(
        #             conversation_id=conversation_id,
        #             prompt_token=usage.prompt_tokens if usage else 0,
        #             completion_token=usage.completion_tokens if usage else 0,
        #             ttft_ms=round(ttft_ms) if ttft_ms is not None else None,
        #             total_ms=round(total_ms),
        #         )
        #     )
        #     db.commit()
        # except Exception:
        #     logger.exception("记录请求指标失败")
        #     db.rollback()

        logger.info("会话 %s 完成一轮问答，%d 字", conversation_id, len(reply))
        yield "event: done\ndata: [DONE]\n\n"
    finally:
        try:
            for row in call_logs:
                db.add(RequestLog(**row))
            if call_logs:
                db.commit()
        except Exception:
            logger.exception("记录调用指标失败")
            db.rollback()
        db.close()


def create_conversation(db: Session,user_id: int, ledger_id: int,payload: ConversationCreate) -> Conversation:
    """创建一个新的对话记录，title 可以不传，created_at 由数据库填"""
    conversation = Conversation(
        title=payload.title,
        user_id=user_id,
        ledger_id=ledger_id,
    )
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return conversation


def update_conversation_title(
    db: Session, conversation_id: int, title: str,user_id: int | None = None
) -> Conversation | None:
    """改会话标题，用于首条消息自动命名。查不到返回 None。"""
    conversation = db.get(Conversation, conversation_id)
    if conversation is None:
        return None
    if user_id is not None and conversation.user_id != user_id:
        return None
    conversation.title = title
    db.commit()
    db.refresh(conversation)
    return conversation


def list_conversations(db: Session,user_id: int, ledger_id: int) -> list[Conversation]:
    """查出所有对话，按 id 升序"""
    stmt = select(Conversation).where(Conversation.user_id== user_id).where(Conversation.ledger_id == ledger_id).order_by(Conversation.id.desc())
    return list(db.scalars(stmt).all())


def get_conversation_detail(db: Session,conversation_id: int,user_id: int | None = None) -> Conversation | None:
    """会话详情，连同它的全部消息一起查出来。查不到返回 None。"""
    stmt = (
        select(Conversation)
        .options(selectinload(Conversation.messages))
        .where(Conversation.id == conversation_id)
    )
    if user_id is not None:
        stmt = stmt.where(Conversation.user_id == user_id)
    return db.scalars(stmt).first()


def retrieve_similar(
    db: Session, query_vec: list[float], conversation_id: int, k: int = 5
) -> list[Message]:
    """在当前会话里找和 query_vec 最相近的 k 条消息（Top-K）。"""
    stmt = (
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .where(Message.embedding.is_not(None))
        .order_by(Message.embedding.cosine_distance(query_vec))
        .limit(k)
    )
    return list(db.scalars(stmt).all())
