from __future__ import annotations

import asyncio
import json
import logging

from fastapi import WebSocket

from app.auth import JwtTokenProvider
from app.models import ChatMessage, ChatType
from app.services.chat_service import ChatService
from app.services.group_service import GroupService

LOGGER = logging.getLogger("aiworkhelper.websocket")


def _truncate_text(text: str | None, max_len: int = 200) -> str:
    if not text:
        return ""
    value = text.strip()
    if len(value) <= max_len:
        return value
    return f"{value[:max_len]}...(truncated:{len(value) - max_len})"


class WebSocketManager:
    def __init__(self, jwt_provider: JwtTokenProvider, chat_service: ChatService, group_service: GroupService) -> None:
        self.jwt_provider = jwt_provider
        self.chat_service = chat_service
        self.group_service = group_service

        # 双向映射：便于按 userId 找连接、按连接找 userId。
        self.uid_to_ws: dict[str, WebSocket] = {}
        self.ws_to_uid: dict[int, str] = {}
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket) -> str | None:
        token = websocket.headers.get("websocket") or websocket.query_params.get("token")
        if not token or not self.jwt_provider.validate_token(token):
            LOGGER.warning("WebSocket连接被拒绝: token无效或缺失, client=%s", websocket.client)
            return None

        user_id = self.jwt_provider.get_user_id_from_token(token)
        if not user_id:
            LOGGER.warning("WebSocket连接被拒绝: 无法从token解析userId, client=%s", websocket.client)
            return None

        await websocket.accept()
        await self._add_connection(websocket, user_id)
        LOGGER.info("WebSocket连接建立: userId=%s, client=%s", user_id, websocket.client)
        return user_id

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            user_id = self.ws_to_uid.pop(id(websocket), None)
            if user_id:
                self.uid_to_ws.pop(user_id, None)
                LOGGER.info("WebSocket连接关闭: userId=%s, client=%s", user_id, websocket.client)

    async def handle_message(self, websocket: WebSocket, payload: str) -> None:
        user_id = self.ws_to_uid.get(id(websocket))
        if not user_id:
            LOGGER.warning("收到WebSocket消息但未找到userId映射: client=%s", websocket.client)
            return

        payload_text = payload.strip()
        if not payload_text or payload_text == "{}":
            LOGGER.debug("忽略WebSocket心跳/空消息: userId=%s", user_id)
            return

        LOGGER.info("收到WebSocket原始消息: userId=%s, payload=%s", user_id, _truncate_text(payload_text, 500))

        try:
            data = json.loads(payload_text)
        except Exception:
            LOGGER.warning("WebSocket消息不是合法JSON: userId=%s, payload=%s", user_id, _truncate_text(payload_text, 300))
            return

        chat_type = data.get("chatType")
        if chat_type is None:
            LOGGER.debug("忽略非聊天消息(chatType为空): userId=%s, payload=%s", user_id, _truncate_text(payload_text, 300))
            return

        message = ChatMessage(
            conversationId=data.get("conversationId"),
            recvId=data.get("recvId"),
            # sendId 始终以 token 解析结果为准，防止客户端伪造发送者身份。
            sendId=user_id,
            chatType=chat_type,
            content=data.get("content"),
            contentType=data.get("contentType") or 1,
        )
        LOGGER.info(
            "解析WebSocket消息: userId=%s, chatType=%s, conversationId=%s, recvId=%s, content=%s",
            user_id,
            message.chatType,
            message.conversationId,
            message.recvId,
            _truncate_text(message.content, 300),
        )

        if message.chatType == ChatType.GROUP:
            await self._handle_group_chat(message)
        elif message.chatType == ChatType.SINGLE:
            await self._handle_private_chat(message)
        else:
            LOGGER.warning("收到未知chatType: userId=%s, chatType=%s", user_id, message.chatType)

    async def _add_connection(self, websocket: WebSocket, user_id: str) -> None:
        async with self._lock:
            old = self.uid_to_ws.get(user_id)
            if old and old.client_state.name == "CONNECTED":
                try:
                    await old.close()
                    LOGGER.info("关闭旧WebSocket连接: userId=%s", user_id)
                except Exception:
                    LOGGER.exception("关闭旧WebSocket连接失败: userId=%s", user_id)
            self.uid_to_ws[user_id] = websocket
            self.ws_to_uid[id(websocket)] = user_id

    async def _send(self, websocket: WebSocket, message: ChatMessage) -> None:
        try:
            await websocket.send_text(message.model_dump_json(by_alias=True))
        except Exception:
            LOGGER.exception("发送WebSocket消息失败: client=%s", websocket.client)

    async def _send_by_user_ids(self, message: ChatMessage, user_ids: list[str] | None = None) -> None:
        if not user_ids:
            LOGGER.info("广播WebSocket消息: chatType=%s", message.chatType)
            for ws in list(self.uid_to_ws.values()):
                await self._send(ws, message)
            return

        for user_id in user_ids:
            ws = self.uid_to_ws.get(user_id)
            if ws:
                await self._send(ws, message)
            else:
                LOGGER.debug("目标用户不在线，跳过发送: userId=%s", user_id)

    async def _handle_private_chat(self, message: ChatMessage) -> None:
        try:
            self.chat_service.save_private_chat(message)
        except Exception:
            LOGGER.exception("保存私聊消息失败: from=%s, to=%s", message.sendId, message.recvId)

        if message.recvId:
            await self._send_by_user_ids(message, [message.recvId])
            LOGGER.info("私聊消息已发送: from=%s, to=%s", message.sendId, message.recvId)
        else:
            LOGGER.warning("私聊消息缺少接收者: from=%s", message.sendId)

    async def _handle_group_chat(self, message: ChatMessage) -> None:
        try:
            self.chat_service.save_group_chat(message)
        except Exception:
            LOGGER.exception("保存群聊消息失败: from=%s, conversationId=%s", message.sendId, message.conversationId)

        group_id = message.conversationId
        if not group_id:
            LOGGER.warning("群聊消息缺少conversationId: from=%s", message.sendId)
            return

        sender_id = message.sendId
        # 兼容旧逻辑：若发送者尚未入群，自动补成员，避免消息无法路由。
        if sender_id and not self.group_service.is_member(group_id, sender_id):
            try:
                self.group_service.add_member(group_id, sender_id)
                LOGGER.info("自动添加群成员: groupId=%s, userId=%s", group_id, sender_id)
            except Exception:
                LOGGER.exception("自动添加群成员失败: groupId=%s, userId=%s", group_id, sender_id)

        members = self.group_service.get_group_member_ids(group_id)
        if not members:
            await self._send_by_user_ids(message)
            LOGGER.warning("群成员为空，已广播给所有在线用户: groupId=%s", group_id)
        else:
            await self._send_by_user_ids(message, members)
            LOGGER.info(
                "群聊消息已分发: groupId=%s, from=%s, memberCount=%s",
                group_id,
                message.sendId,
                len(members),
            )
