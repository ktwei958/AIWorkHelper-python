from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass


_current_user_id: ContextVar[str | None] = ContextVar("current_user_id", default=None)


@dataclass
class ChatContext:
    relation_id: str | None = None
    start_time: int | None = None
    end_time: int | None = None


_chat_context: ContextVar[ChatContext | None] = ContextVar("chat_context", default=None)


def set_current_user_id(user_id: str | None) -> None:
    # 仅在当前请求/协程上下文生效，不会污染其他并发会话。
    _current_user_id.set(user_id)


def get_current_user_id() -> str | None:
    return _current_user_id.get()


def clear_current_user_id() -> None:
    _current_user_id.set(None)


def set_chat_context(relation_id: str | None, start_time: int | None, end_time: int | None) -> None:
    # 供工具函数读取当前会话关联信息（会话ID与时间范围）。
    _chat_context.set(ChatContext(relation_id=relation_id, start_time=start_time, end_time=end_time))


def get_chat_context() -> ChatContext | None:
    return _chat_context.get()


def clear_chat_context() -> None:
    _chat_context.set(None)
