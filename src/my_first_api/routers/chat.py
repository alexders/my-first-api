"""聊天相关的路由：SSE 流式输出。"""

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from openai import AsyncOpenAI
from sqlalchemy.orm import Session
from starlette import status

from ..db import get_db
from ..deps import get_current_user
from ..llm import get_llm_client
from ..models import User
from ..schemas import (
    ConversationCreate,
    ConversationDetail,
    ConversationPublic,
    ConversationUpdate,
)
from ..services import chat as service
from ..services import ledgers as ledger_services

router = APIRouter(prefix="/chat", tags=["chat"])


@router.get("/stream")
async def chat_stream(
    conversation_id: int,
    message: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    client: AsyncOpenAI = Depends(get_llm_client),
):
    """流式输出模型的回答，同时把这一轮的问答存进数据库。"""
    # 先查出这个会话是否存在，并校验归属
    conversation = service.get_conversation_detail(
        db, conversation_id, user_id=user.id
    )
    if not conversation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found"
        )
    if conversation.ledger_id is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="会话缺少账本归属",
        )
    # 下面返回一个 StreamingResponse，里面的内容是一个异步生成器
    return StreamingResponse(
        service.event_stream(
            conversation_id, conversation.ledger_id, message, client
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # 禁用 Nginx 的缓冲
        },
    )


@router.post(
    "/conversations",
    response_model=ConversationPublic,
    status_code=status.HTTP_201_CREATED,
)
def create_conversation(
        payload: ConversationCreate,
        ledger_id: int,
        db: Session = Depends(get_db),
        user: User = Depends(get_current_user),):
    """在指定账本下创建会话，账本必须属于当前用户。"""
    if (
        ledger_services.get_ledger(db, user_id=user.id, ledger_id=ledger_id)
        is None
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="未找到指定账本"
        )
    conversation = service.create_conversation(db, user.id, ledger_id ,payload)
    return conversation


@router.patch(
    "/conversations/{conversation_id}",
    response_model=ConversationPublic,
)
def update_conversation(
    conversation_id: int,
    payload: ConversationUpdate,
    user:User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """修改会话标题，用于首条消息自动命名。"""
    conversation = service.update_conversation_title(
        db, conversation_id, payload.title,user_id=user.id
    )
    if not conversation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )
    return conversation


@router.get("/conversations", response_model=list[ConversationPublic])
def list_conversations(ledger_id: int,db: Session = Depends(get_db),user: User = Depends(get_current_user)):
    """查出所有对话，按 id 降序"""

    conversation = service.list_conversations(db,user_id=user.id,ledger_id=ledger_id)
    return conversation


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(conversation_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """会话详情，连同它的全部消息一起查出来。查不到返回 404。"""
    conversation = service.get_conversation_detail(db, conversation_id,user_id=user.id)
    if not conversation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found"
        )
    return conversation
