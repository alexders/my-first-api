"""接口的请求 / 响应契约（Pydantic 模型）。

这里只描述"进出接口的数据长什么样"，不涉及数据库。
数据库实体在 models.py，连接与会话在 db.py。
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ItemCreate(BaseModel):
    """POST /items/ 的请求体。

    不包含 id：新增时 id 由数据库自增生成，客户端无从提供。
    """

    name: str
    description: str | None = None
    price: float
    tax: float | None = None
    cost: float


class ItemPublic(BaseModel):
    """对外返回的 Item。

    不含 tax / cost：成本价属于内部数据，不对外暴露。
    from_attributes 让 Pydantic 能从 SQLAlchemy 的 ORM 对象读取属性。
    """

    id: int
    name: str
    description: str | None = None
    price: float

    model_config = ConfigDict(from_attributes=True)


class Customer(BaseModel):
    """POST /customers/ 的请求体（当前只用于练请求体校验，尚未落库）。"""

    name: str
    description: str | None = None
    price: float
    tax: float | None = None
    tags: set[str] = set()


class ConversationCreate(BaseModel):
    """POST /conversations/ 的请求体。"""

    title: str | None = None


class ConversationUpdate(BaseModel):
    """PATCH /conversations/{id} 的请求体。"""

    title: str = Field(min_length=1, max_length=200)


class ConversationPublic(BaseModel):
    """对外返回的 Conversation。"""

    id: int
    title: str | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class MessagePublic(BaseModel):
    """对外返回的 Message。"""

    id: int
    conversation_id: int
    role: str
    content: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ConversationDetail(ConversationPublic):
    """对外返回的 Conversation 详情，包含消息列表。"""

    messages: list[MessagePublic] = []


class ExpenseItem(BaseModel):
    """从一句自然语言里抽取出的一笔支出。"""

    amount: float
    category: Literal["餐饮", "交通", "购物", "其他"]
    note: str | None = None


class ExpenseExtraction(BaseModel):
    """一次抽取的结果。json_object 模式要求顶层是对象，所以用 items 包裹。"""

    items: list[ExpenseItem] = []


class ExtractRequest(BaseModel):
    """POST /ai/extract 的请求体。"""

    text: str = Field(min_length=1, max_length=500)


class ExpensePublic(BaseModel):
    """对外返回的一笔支出。"""

    id: int
    amount: Decimal
    category: str
    spent_at: date
    note: str | None = None

    model_config = ConfigDict(from_attributes=True)


class ExpenseList(BaseModel):
    """账目列表，附带合计和笔数。"""

    items: list[ExpensePublic]
    total: Decimal
    count: int

class ExpenseUpdate(BaseModel):
    """PATCH /expenses/{id} 的请求体，字段都可选，只改传了的。"""

    amount: Decimal | None = Field(default=None, gt=0)
    category: str | None = None
    spent_at: date | None = None
    note: str | None = None

class RegisterRequest(BaseModel):
    """POST /auth/register 的请求体。"""

    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=6, max_length=72)

class LoginRequest(BaseModel):
    """POST /auth/login 的请求体。"""

    username: str
    password: str

class TokenResponse(BaseModel):
    """登录 / 注册成功后返回的令牌。"""

    access_token: str
    token_type: str = "bearer"

class UserPublic(BaseModel):
    """对外返回的用户信息，不含密码哈希。"""

    id: int
    username: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

class LedgerCreate(BaseModel):
        """POST /ledgers 的请求体。"""

        name: str = Field(min_length=1, max_length=50)

class LedgerUpdate(BaseModel):
        """PATCH /ledgers/{id} 的请求体。"""

        name: str = Field(min_length=1, max_length=50)

class LedgerPublic(BaseModel):
        """对外返回的账本。"""

        id: int
        name: str
        created_at: datetime

        model_config = ConfigDict(from_attributes=True)