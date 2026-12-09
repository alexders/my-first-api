"""意图分类：决定请求走便宜模型还是业务模型。"""

import logging
from typing import Literal

from openai import AsyncOpenAI
from pydantic import BaseModel, ValidationError

from ..config import get_settings
from ..llm import get_llm_client

logger = logging.getLogger(__name__)
Intent = Literal["chat", "query", "write", "recall", "unknown"]


class IntentResult(BaseModel):
    intent: Intent


CLASSIFIER_PROMPT = """你是意图分类器。只判断用户这句话的意图，不回答问题。

分类：
- chat：打招呼、闲聊、情绪表达、通用知识、建议、日程安排等不需要账目数据的请求
- query：查询某天、某段时间或某类别的支出、金额、合计、统计，
  以及生成月度/周度消费报告、分类占比、趋势对比
- write：记录、补记一笔支出
- recall：回忆用户过去说过的话或聊天原文
- unknown：无法判断

规则：
1. 涉及金额、消费、支出、账目数据，必须判为 query 或 write，绝不能判成 chat
2. 请求安排时间、做计划、给建议，判为 chat
3. 只是提到日期但没有账目意图，判为 chat
4. 不确定时输出 unknown
5. 用户要求“出报告、汇总、趋势、占比、对比”时，判为 query，不能判成 chat
只输出 JSON：{"intent": "chat"}
"""


async def classify_intent(
    message: str,
    client: AsyncOpenAI | None = None,
    usage_holder: dict | None = None,
) -> Intent:
    """分类失败一律返回 unknown，让调用方走安全路径。"""
    client = client or get_llm_client()
    settings = get_settings()
    try:
        resp = await client.chat.completions.create(
            model=settings.router_model,
            messages=[
                {"role": "system", "content": CLASSIFIER_PROMPT},
                {"role": "user", "content": message},
            ],
            temperature=0,
            response_format={"type": "json_object"},
            max_tokens=50,
        )
        if usage_holder is not None and resp.usage is not None:
            usage_holder["usage"] = resp.usage
        content = resp.choices[0].message.content or ""
        return IntentResult.model_validate_json(content).intent
    except ValidationError:
        logger.warning("意图分类输出无法解析：%s", message)
        return "unknown"
    except Exception:
        logger.exception("意图分类失败，按 unknown 处理")
        return "unknown"
