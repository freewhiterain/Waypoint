"""
消息相关的 Pydantic 模型
"""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, field_validator

MAX_MESSAGE_LENGTH = 4000


class MessageCreate(BaseModel):
    """创建消息"""
    content: str

    @field_validator("content")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("消息内容不能为空")
        if len(value) > MAX_MESSAGE_LENGTH:
            raise ValueError("消息内容不能超过 4000 字")
        return value


class MessageResponse(BaseModel):
    """消息响应"""
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    conversation_id: uuid.UUID
    role: str
    content: str
    extra_info: dict
    created_at: datetime
