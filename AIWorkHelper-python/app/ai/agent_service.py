from __future__ import annotations

from datetime import datetime, timedelta
import logging
from typing import Any

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.ai.context import clear_chat_context, clear_current_user_id, set_chat_context, set_current_user_id
from app.ai.memory import SummaryBufferChatMemory
from app.config import Settings

LOGGER = logging.getLogger("aiworkhelper.agent")


class AgentService:
    def __init__(self, settings: Settings, tools: list, memory: SummaryBufferChatMemory) -> None:
        self.settings = settings
        self.tools = tools
        self.memory = memory

        # 这里使用 DashScope 的 OpenAI 兼容接口，便于与 LangChain 对接。
        self.chat_model = ChatOpenAI(
            model=settings.dashscope_chat_model,
            temperature=settings.dashscope_chat_temperature,
            api_key=settings.dashscope_api_key or "EMPTY",
            base_url=settings.dashscope_base_url,
        )
        self.agent = create_agent(model=self.chat_model, tools=self.tools)

    def chat(
        self,
        user_id: str,
        user_input: str,
        relation_id: str | None,
        start_time: int | None,
        end_time: int | None,
    ) -> str:
        if not self.settings.dashscope_api_key:
            return (
                "未检测到 DashScope API Key。请在 DASHSCOPE_API_KEY 或 "
                "SPRING_AI_DASHSCOPE_API_KEY 中配置，或在 "
                "AIWorkHelper-Java/src/main/resources/application.yml 中配置 "
                "spring.ai.dashscope.api-key / dashscope.api-key。"
            )

        # 使用 ContextVar 传递当前用户与会话信息，供工具函数在链路内读取。
        set_current_user_id(user_id)
        set_chat_context(relation_id, start_time, end_time)

        try:
            history = self.memory.get(user_id, last_n=20)
            # Prompt 结构：系统提示词 + 摘要/历史 + 当前用户输入。
            messages: list[BaseMessage] = [SystemMessage(content=self._build_system_prompt())]
            messages.extend(history)
            messages.append(HumanMessage(content=user_input))
            response = self.agent.invoke({"messages": messages})
            output = self._extract_agent_output(response)
            self.memory.add_user_ai(user_id, user_input, output)
            return output
        except Exception as exc:
            LOGGER.exception("Agent处理失败: userId=%s, relationId=%s", user_id, relation_id)
            return f"Sorry, failed to process request: {exc}"
        finally:
            # 无论成功失败都清理上下文，避免串会话。
            clear_current_user_id()
            clear_chat_context()

    def _extract_agent_output(self, response: Any) -> str:
        if isinstance(response, dict):
            messages = response.get("messages")
            if isinstance(messages, list):
                for message in reversed(messages):
                    if isinstance(message, AIMessage):
                        text = self._stringify_content(message.content)
                        if text:
                            return text
                    elif isinstance(message, dict) and message.get("role") == "assistant":
                        text = self._stringify_content(message.get("content"))
                        if text:
                            return text

            output = response.get("output")
            if isinstance(output, str) and output:
                return output
        return self._stringify_content(response)

    def _stringify_content(self, content: Any) -> str:
        if content is None:
            return ""
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts: list[str] = []
            for item in content:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, dict):
                    text = item.get("text")
                    if isinstance(text, str):
                        parts.append(text)
                    else:
                        nested = item.get("content")
                        if isinstance(nested, str):
                            parts.append(nested)
            return "\n".join(part for part in parts if part).strip()
        return str(content)

    def _build_system_prompt(self) -> str:
        now = datetime.now()
        now_ts = int(now.timestamp())
        tomorrow_zero = datetime.combine((now + timedelta(days=1)).date(), datetime.min.time())
        tomorrow_zero_ts = int(tomorrow_zero.timestamp())

        return (
            "You are an intelligent office assistant.\n\n"
            "Current time info:\n"
            f"- Current datetime: {now.strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"- Current timestamp: {now_ts}\n"
            f"- Tomorrow 00:00 timestamp: {tomorrow_zero_ts}\n\n"
            "Available tools include todo management, approvals, knowledge query, chat log retrieval, file memory, and time parsing.\n"
            "Rules:\n"
            "1. Use tools whenever business data is needed.\n"
            "2. For time expressions, parse to unix timestamp before creating tasks or approvals.\n"
            "3. If user asks to summarize chat, use summarizeChatLogs first.\n"
            "4. If user asks to update knowledge from uploaded file, call getLatestUploadedFilePath then updateKnowledge.\n"
            "5. Reply in Chinese and keep response concise and professional."
        )
