"""注册、登录与当前用户。"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette import status

from ..db import get_db
from ..deps import get_current_user
from ..models import Ledger, User
from ..schemas import LoginRequest, RegisterRequest, TokenResponse, UserPublic
from ..services.auth import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/auth",tags=["auth"])

@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_user(payload:RegisterRequest,db:Session=Depends(get_db)):
    """注册新用户，成功后直接返回令牌，前端无需再登录一次。"""
    exists =db.scalar(
        select(User)
        .where(User.username==payload.username)
    )
    if exists is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="用户名已存在",
        )
    user = User(
        username=payload.username,
        password_hash = hash_password(payload.password),
    )
    db.add(user)
    db.flush()  # 拿到自增 id，但还不提交
    db.add(Ledger(user_id=user.id, name="默认账本"))
    db.commit()
    db.refresh(user)
    return TokenResponse(access_token=create_access_token(user.id))


@router.post(
    "/login",
    response_model=TokenResponse
)
def login(payload:LoginRequest,db:Session=Depends(get_db)):
    """登录失败统一提示，避免泄露用户名是否存在。"""
    user = db.scalar(
        select(User)
        .where(User.username==payload.username)
    )
    if user is None or not  verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户名或密码错误",
        )
    return TokenResponse(access_token=create_access_token(user.id))

@router.get("/me", response_model=UserPublic)
def me(user: User = Depends(get_current_user)):
    """返回当前登录用户，前端用来校验 token 是否还有效。"""
    return user
