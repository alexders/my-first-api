"""密码哈希与 JWT 签发/校验。"""

import logging
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt

from ..config import get_settings

logger = logging.getLogger(__name__)
#加密算法
ALGORITHM = "HS256"

def hash_password(password:str) ->str:
    """生成 bcrypt 哈希，长度限制由注册 schema 保证（<=72 字节）。"""
    return bcrypt.hashpw(password.encode(),bcrypt.gensalt()).decode()


def verify_password(password:str, hashed_password:str) -> bool:
    """校验密码，哈希格式异常时按失败处理。"""
    try:
        return bcrypt.checkpw(password.encode(),hashed_password.encode())
    except ValueError:
        return False

def decode_token(token:str) -> int |None:
    """校验令牌并取出用户 id，失败返回 None。"""
    settings = get_settings()
    if not settings.jwt_secret:
        return  None
    try:
        payload = jwt.decode(token,settings.jwt_secret,algorithms=[ALGORITHM])
        return  int(payload["sub"])
    except (jwt.InvalidTokenError,KeyError,TypeError,ValueError):
        return None


def create_access_token(user_id: int) -> str:
    """签发访问令牌，payload 只放用户 id 和过期时间。"""
    settings = get_settings()
    if not settings.jwt_secret:
        raise RuntimeError("JWT_SECRET 未配置，请在 .env 中设置")
    expire = datetime.now(UTC) + timedelta(minutes=settings.jwt_expire_minutes)
    payload = {"sub": str(user_id), "exp": expire}
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)