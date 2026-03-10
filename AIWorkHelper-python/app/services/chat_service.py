from __future__ import annotations

import logging
import time

from pymongo import DESCENDING
from pymongo.database import Database

from app.exceptions import BusinessException
from app.models import ChatMessage

LOGGER = logging.getLogger("aiworkhelper.chat")


class ChatService:
    def __init__(self, db: Database) -> None:
        self.chat_logs = db["chat_log"]
        self.agent_service = None

    def bind_agent_service(self, agent_service) -> None:
        # 启动阶段注入 AgentService，解耦服务构造顺序。
        self.agent_service = agent_service

    def save_private_chat(self, message: ChatMessage) -> None:
        LOGGER.info("保存私聊消息: from=%s, to=%s", message.sendId, message.recvId)
        self._save_chat_log(message)

    def save_group_chat(self, message: ChatMessage) -> None:
        LOGGER.info("保存群聊消息: from=%s, conversationId=%s", message.sendId, message.conversationId)
        self._save_chat_log(message)

    def handle_ai_chat(
        self,
        user_id: str,
        content: str,
        relation_id: str | None,
        start_time: int | None,
        end_time: int | None,
    ) -> str:
        if not self.agent_service:
            raise BusinessException("agent service not initialized")
        preview = content
        if preview and len(preview) > 200:
            preview = f"{preview[:200]}...(truncated:{len(preview) - 200})"
        LOGGER.info(
            "处理AI聊天: userId=%s, relationId=%s, startTime=%s, endTime=%s, content=%s",
            user_id,
            relation_id,
            start_time,
            end_time,
            preview,
        )
        try:
            # 统一由 AgentService 承担“上下文拼装 + 工具调用 + 文本生成”。
            result = self.agent_service.chat(user_id, content, relation_id, start_time, end_time)
            LOGGER.info(
                "AI响应成功: relationId=%s, responseLength=%s",
                relation_id,
                len(result) if result else 0,
            )
            return result
        except Exception:
            LOGGER.exception("AI聊天处理失败: userId=%s, relationId=%s", user_id, relation_id)
            return "AI service temporarily unavailable."

    def get_chat_history(self, conversation_id: str, limit: int) -> list[ChatMessage]:
        if not conversation_id:
            return []

        cursor = self.chat_logs.find({"conversationId": conversation_id}).sort("sendTime", DESCENDING).limit(limit)
        return [
            ChatMessage(
                conversationId=item.get("conversationId"),
                sendId=item.get("sendId"),
                recvId=item.get("recvId"),
                chatType=item.get("chatType"),
                content=item.get("msgContent"),
                contentType=1,
            )
            for item in cursor
        ]

    def _save_chat_log(self, message: ChatMessage) -> None:
        now = int(time.time())
        try:
            # 聊天记录统一落到 chat_log，便于历史查询与 AI 总结。
            self.chat_logs.insert_one(
                {
                    "conversationId": message.conversationId,
                    "sendId": message.sendId,
                    "recvId": message.recvId,
                    "chatType": message.chatType,
                    "msgContent": message.content,
                    "sendTime": now,
                    "createAt": now,
                    "updateAt": now,
                }
            )
            LOGGER.debug("聊天消息已保存: conversationId=%s, sendId=%s", message.conversationId, message.sendId)
        except Exception:
            LOGGER.exception("保存聊天消息失败: conversationId=%s, sendId=%s", message.conversationId, message.sendId)
