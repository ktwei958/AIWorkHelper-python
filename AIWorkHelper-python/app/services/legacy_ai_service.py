from __future__ import annotations

from collections import defaultdict


class LegacyAIService:
    def __init__(self) -> None:
        self.conversation_history: dict[str, list[dict[str, str]]] = defaultdict(list)

    def chat(self, user_id: str, message: str, conversation_id: str) -> str:
        # Preserved API surface only. Main AI path uses LangChain AgentService.
        self.add_message_to_history(conversation_id, "user", message)
        response = "AI service via legacy endpoint is not enabled."
        self.add_message_to_history(conversation_id, "assistant", response)
        return response

    def clear_history(self, conversation_id: str) -> None:
        self.conversation_history.pop(conversation_id, None)

    def add_message_to_history(self, conversation_id: str, role: str, content: str) -> None:
        if not conversation_id:
            return
        self.conversation_history[conversation_id].append({"role": role, "content": content})
