from __future__ import annotations

from dataclasses import dataclass
from threading import RLock

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage


SUMMARY_PROMPT_TEMPLATE = """
Summarize the dialog in concise Chinese while preserving critical facts.

Current summary:
{current_summary}

New dialog:
{new_dialog}

Return only the updated summary.
""".strip()


@dataclass
class SessionDebugInfo:
    conversation_id: str
    exists: bool
    summary: str | None
    history_size: int


class SummaryBufferChatMemory:
    def __init__(self, chat_model: BaseChatModel, max_token_limit: int = 2000) -> None:
        self.chat_model = chat_model
        self.max_token_limit = max_token_limit
        self._history: dict[str, list[BaseMessage]] = {}
        self._summary: dict[str, str] = {}
        # 内存结构会被并发请求读写，需加锁保护。
        self._lock = RLock()

    def add_user_ai(self, conversation_id: str, user_text: str, ai_text: str) -> None:
        with self._lock:
            history = self._history.setdefault(conversation_id, [])
            history.append(HumanMessage(content=user_text))
            history.append(AIMessage(content=ai_text))
            # 超过阈值就做摘要压缩，控制 prompt 长度与成本。
            if self.estimate_token_count(conversation_id) > self.max_token_limit:
                self._generate_summary(conversation_id)

    def get(self, conversation_id: str, last_n: int = 20) -> list[BaseMessage]:
        with self._lock:
            result: list[BaseMessage] = []
            summary = self._summary.get(conversation_id)
            if summary:
                result.append(SystemMessage(content=f"Conversation summary: {summary}"))
            history = self._history.get(conversation_id, [])
            if history:
                result.extend(history[max(0, len(history) - last_n) :])
            return result

    def clear(self, conversation_id: str) -> None:
        with self._lock:
            self._history.pop(conversation_id, None)
            self._summary.pop(conversation_id, None)

    def clear_all(self) -> None:
        with self._lock:
            self._history.clear()
            self._summary.clear()

    def estimate_token_count(self, conversation_id: str) -> int:
        history = self._history.get(conversation_id, [])
        char_count = sum(len(msg.content) for msg in history if isinstance(msg.content, str))
        summary = self._summary.get(conversation_id)
        if summary:
            char_count += len(summary)
        return int(char_count * 1.5)

    def get_session_count(self) -> int:
        return len(self._history)

    def get_debug_info(self, conversation_id: str) -> dict[str, object]:
        return {
            "conversationId": conversation_id,
            "exists": conversation_id in self._history,
            "summary": self._summary.get(conversation_id),
            "historySize": len(self._history.get(conversation_id, [])),
        }

    def get_all_debug_info(self) -> list[dict[str, object]]:
        return [self.get_debug_info(conversation_id) for conversation_id in self._history.keys()]

    def _generate_summary(self, conversation_id: str) -> None:
        history = self._history.get(conversation_id, [])
        if not history:
            return

        dialog_lines: list[str] = []
        for msg in history:
            role = "User" if isinstance(msg, HumanMessage) else "Assistant"
            content = msg.content if isinstance(msg.content, str) else str(msg.content)
            dialog_lines.append(f"{role}: {content}")

        prompt = SUMMARY_PROMPT_TEMPLATE.format(
            current_summary=self._summary.get(conversation_id, "(none)"),
            new_dialog="\n".join(dialog_lines),
        )

        try:
            response = self.chat_model.invoke(prompt)
            content = response.content if isinstance(response.content, str) else str(response.content)
            if content.strip():
                self._summary[conversation_id] = content.strip()
                self._history[conversation_id] = []
        except Exception:
            # 摘要失败时保留最近几轮，避免上下文完全丢失。
            self._history[conversation_id] = history[max(0, len(history) - 10) :]
