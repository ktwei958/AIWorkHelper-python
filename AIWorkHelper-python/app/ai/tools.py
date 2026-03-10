from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from langchain_core.tools import tool
from pymongo import ASCENDING
from pymongo.database import Database

from app.ai.context import get_chat_context, get_current_user_id
from app.database import as_str_id, id_in_candidates
from app.ai.pdf_processor import PDFProcessor
from app.ai.vector_store import VectorStoreService
from app.exceptions import BusinessException
from app.models import (
    ApprovalListRequest,
    ApprovalStatus,
    ApprovalType,
    ApprovalRequest,
    GoOut,
    Leave,
    MakeCard,
    TimeFormatType,
    TodoListRequest,
    TodoRequest,
    TodoStatus,
)
from app.services.approval_service import ApprovalService
from app.services.todo_service import TodoService
from app.services.user_service import UserService


@dataclass
class UploadedFile:
    file_path: str
    original_name: str
    upload_time: datetime


class FileTools:
    # 仅保留最近 1 小时上传记录，避免内存无限增长。
    MEMORY_RETENTION_SECONDS = 3600
    user_file_memory: dict[str, list[UploadedFile]] = {}

    @classmethod
    def save_uploaded_file(cls, user_id: str, file_path: str, original_name: str | None) -> None:
        if not user_id or not file_path:
            return
        files = cls.user_file_memory.setdefault(user_id, [])
        cls._prune(files)
        files.append(UploadedFile(file_path=file_path, original_name=original_name or file_path, upload_time=datetime.now()))

    @classmethod
    def get_uploaded_files(cls, user_id: str) -> list[UploadedFile]:
        if not user_id:
            return []
        files = cls.user_file_memory.get(user_id, [])
        cls._prune(files)
        return list(files)

    @classmethod
    def clear_user_file_memory(cls, user_id: str) -> None:
        cls.user_file_memory.pop(user_id, None)

    @classmethod
    def _prune(cls, files: list[UploadedFile]) -> None:
        now = time.time()
        files[:] = [f for f in files if (now - f.upload_time.timestamp()) <= cls.MEMORY_RETENTION_SECONDS]


class AITools:
    def __init__(
        self,
        db: Database,
        user_service: UserService,
        todo_service: TodoService,
        approval_service: ApprovalService,
        vector_store_service: VectorStoreService,
        pdf_processor: PDFProcessor,
    ) -> None:
        self.db = db
        self.user_service = user_service
        self.todo_service = todo_service
        self.approval_service = approval_service
        self.vector_store_service = vector_store_service
        self.pdf_processor = pdf_processor

        self.chat_logs = db["chat_log"]
        self.users = db["user"]

    def build(self):
        # 所有 @tool 都在此统一注册，Agent 会按语义自动选择调用。
        @tool
        def createTodo(
            title: str,
            desc: str | None,
            deadlineAt: int | None,
            executorNames: list[str] | None = None,
        ) -> str:
            """Create a todo item. Use when user asks to create/add a new todo task."""
            try:
                request = TodoRequest(
                    title=title or "Untitled todo",
                    desc=desc or f"Todo item: {title}",
                    deadlineAt=deadlineAt or (int(time.time()) + 86400),
                )

                execute_ids: list[str] = []
                for name in executorNames or []:
                    if self._looks_like_user_id(name):
                        execute_ids.append(name)
                    else:
                        user_id = self.user_service.get_user_id_by_name(name)
                        if user_id:
                            execute_ids.append(user_id)

                current_user_id = get_current_user_id()
                if not execute_ids and current_user_id:
                    execute_ids.append(current_user_id)
                request.executeIds = execute_ids
                request.status = TodoStatus.PENDING

                todo_id = self.todo_service.create(request, current_user_id=current_user_id or "")
                return (
                    f"Todo created successfully.\n"
                    f"Title: {request.title}\n"
                    f"Deadline: {self._format_timestamp(request.deadlineAt)}\n"
                    f"Todo ID: {todo_id}"
                )
            except Exception as exc:
                return f"Failed to create todo: {exc}"

        @tool
        def findTodos(startTime: int | None = None, endTime: int | None = None) -> str:
            """Find todo list. Use when user asks to list/query todo tasks."""
            try:
                request = TodoListRequest(startTime=startTime if startTime and startTime > 0 else None, endTime=endTime if endTime and endTime > 0 else None, page=1, count=10)
                current_user_id = get_current_user_id()
                result = self.todo_service.list(request, current_user_id=current_user_id or "")
                if not result.data:
                    return "No todos found."

                lines = ["Todo items:", ""]
                for idx, todo in enumerate(result.data, start=1):
                    lines.append(f"{idx}. {todo.title}")
                    lines.append(f"   Status: {self._todo_status_name(todo.todoStatus)}")
                    lines.append(f"   Deadline: {self._format_timestamp(todo.deadlineAt)}")
                    if todo.desc:
                        lines.append(f"   Desc: {todo.desc}")
                    lines.append("")
                return "\n".join(lines)
            except Exception as exc:
                return f"Failed to query todos: {exc}"

        @tool
        def createLeaveApproval(
            leaveType: int,
            startTime: int,
            endTime: int,
            reason: str,
            timeType: int | None = None,
        ) -> str:
            """Create leave approval. leaveType: 1 personal, 2 rest, 3 sick ... 9 breastfeeding."""
            try:
                req = ApprovalRequest(type=ApprovalType.LEAVE, title="Leave approval")
                req.leave = Leave(
                    type=leaveType or 1,
                    startTime=startTime,
                    endTime=endTime,
                    reason=reason or "Leave",
                    timeType=timeType or TimeFormatType.DAY,
                )
                approval_id = self.approval_service.create(req, current_user_id=get_current_user_id() or "")
                return (
                    f"Leave approval created successfully.\n"
                    f"Approval ID: {approval_id}\n"
                    f"Type: {self._leave_type_name(req.leave.type)}\n"
                    f"Time: {self._format_timestamp(req.leave.startTime)} to {self._format_timestamp(req.leave.endTime)}\n"
                    f"Reason: {req.leave.reason}"
                )
            except Exception as exc:
                return f"Failed to create leave approval: {exc}"

        @tool
        def createPunchApproval(makeCardDate: int, checkType: int, reason: str) -> str:
            """Create make-card approval. checkType: 1 on work, 2 off work."""
            try:
                req = ApprovalRequest(type=ApprovalType.MAKE_CARD, title="Make-card approval")
                req.makeCard = MakeCard(date=makeCardDate, checkType=checkType or 2, reason=reason or "Make card")
                approval_id = self.approval_service.create(req, current_user_id=get_current_user_id() or "")
                check_name = "On work" if req.makeCard.checkType == 1 else "Off work"
                return (
                    f"Make-card approval created successfully.\n"
                    f"Approval ID: {approval_id}\n"
                    f"Time: {self._format_timestamp(req.makeCard.date)}\n"
                    f"Type: {check_name}\n"
                    f"Reason: {req.makeCard.reason}"
                )
            except Exception as exc:
                return f"Failed to create make-card approval: {exc}"

        @tool
        def createGoOutApproval(startTime: int, endTime: int, reason: str) -> str:
            """Create go-out approval."""
            try:
                req = ApprovalRequest(type=ApprovalType.GO_OUT, title="Go-out approval")
                req.goOut = GoOut(startTime=startTime, endTime=endTime, reason=reason or "Go out")
                approval_id = self.approval_service.create(req, current_user_id=get_current_user_id() or "")
                return (
                    f"Go-out approval created successfully.\n"
                    f"Approval ID: {approval_id}\n"
                    f"Time: {self._format_timestamp(req.goOut.startTime)} to {self._format_timestamp(req.goOut.endTime)}\n"
                    f"Reason: {req.goOut.reason}"
                )
            except Exception as exc:
                return f"Failed to create go-out approval: {exc}"

        @tool
        def findApprovals(queryType: int | None = None) -> str:
            """Find approval records. queryType: 1 submitted by me, 2 waiting for me."""
            try:
                req = ApprovalListRequest(type=queryType or 1, page=1, count=10)
                result = self.approval_service.list(req, current_user_id=get_current_user_id() or "")
                if not result.data:
                    return "No approvals found."

                lines = ["Approval records:", ""]
                for idx, approval in enumerate(result.data, start=1):
                    lines.append(f"{idx}. {self._approval_type_name(approval.type)}")
                    lines.append(f"   Status: {self._approval_status_name(approval.status)}")
                    lines.append(f"   Created: {self._format_timestamp(approval.createAt)}")
                    if approval.leave:
                        lines.append(f"   Leave type: {self._leave_type_name(approval.leave.type)}")
                        lines.append(
                            f"   Time: {self._format_timestamp(approval.leave.startTime)} to {self._format_timestamp(approval.leave.endTime)}"
                        )
                    lines.append("")
                return "\n".join(lines)
            except Exception as exc:
                return f"Failed to query approvals: {exc}"

        @tool
        def queryKnowledge(question: str) -> str:
            """Query knowledge base for company policy/docs/regulations."""
            try:
                docs = self.vector_store_service.search_similar(question, 3)
                if not docs:
                    return "No relevant knowledge found. Upload PDF and update knowledge base first."

                chunks = ["Relevant knowledge from vector store:", ""]
                for idx, doc in enumerate(docs, start=1):
                    chunks.append(f"[Doc {idx}]\n{doc.content}\n")
                return "\n".join(chunks)
            except Exception as exc:
                return f"Knowledge query failed: {exc}"

        @tool
        def updateKnowledge(filePath: str | None = None) -> str:
            """Update knowledge base from PDF. If filePath missing, use latest uploaded file."""
            try:
                path = filePath
                if not path:
                    # 未显式传路径时，默认取当前用户最近上传文件。
                    user_id = get_current_user_id()
                    files = FileTools.get_uploaded_files(user_id or "")
                    if files:
                        path = files[-1].file_path

                if not path:
                    return "Please upload a PDF first or provide file path."

                resolved = Path(path)
                if not resolved.is_absolute():
                    resolved = Path.cwd() / resolved
                if not resolved.exists():
                    return f"File does not exist: {resolved}"

                chunks = self.pdf_processor.load_and_split_pdf(str(resolved), 500, 50)
                self.vector_store_service.add_documents(chunks)
                return (
                    f"Knowledge base updated successfully.\n"
                    f"File: {resolved}\n"
                    f"Chunk count: {len(chunks)}\n"
                    f"Vector store size: {self.vector_store_service.size()}"
                )
            except Exception as exc:
                return f"Knowledge update failed: {exc}"

        @tool
        def clearKnowledge() -> str:
            """Clear all knowledge base vectors."""
            try:
                size_before = self.vector_store_service.size()
                self.vector_store_service.clear()
                return (
                    f"Knowledge base cleared.\n"
                    f"Size before: {size_before}\n"
                    f"Size after: {self.vector_store_service.size()}"
                )
            except Exception as exc:
                return f"Failed to clear knowledge base: {exc}"

        @tool
        def parseTime(timeText: str) -> int | None:
            """Parse natural language time into unix seconds."""
            try:
                dt = self._parse_time_text(timeText)
                if not dt:
                    return None
                return int(dt.timestamp())
            except Exception:
                return None

        @tool
        def getCurrentTime() -> str:
            """Get current time and useful timestamp references."""
            now = datetime.now()
            now_ts = int(now.timestamp())
            tomorrow_zero = datetime.fromtimestamp(now_ts).replace(hour=0, minute=0, second=0, microsecond=0)
            tomorrow_zero_ts = int((tomorrow_zero.timestamp() + 86400))
            return (
                f"Current time: {now.strftime('%Y-%m-%d %H:%M:%S')}\n"
                f"Current timestamp: {now_ts}\n"
                f"Tomorrow 00:00 timestamp: {tomorrow_zero_ts}\n"
                f"Tomorrow 09:00 timestamp: {tomorrow_zero_ts + 9 * 3600}\n"
                f"Tomorrow 14:00 timestamp: {tomorrow_zero_ts + 14 * 3600}"
            )

        @tool
        def getUserIdByName(userName: str) -> str | None:
            """Get user id by username."""
            return self.user_service.get_user_id_by_name(userName)

        @tool
        def getChatLogs(limit: int | None = None) -> str:
            """Get chat logs for current relation/session context."""
            ctx = get_chat_context()
            if not ctx or not ctx.relation_id:
                return "Cannot get chat logs: relation id missing."

            conversation_id = ctx.relation_id
            start_time = ctx.start_time
            end_time = ctx.end_time
            if (not start_time) and (not end_time):
                # 未指定时间范围时，默认查询最近 24 小时聊天记录。
                end_time = int(time.time())
                start_time = end_time - 24 * 3600

            record_limit = limit if limit and limit > 0 else 50
            query = {"conversationId": conversation_id}
            if start_time is not None and end_time is not None:
                query["sendTime"] = {"$gte": start_time, "$lte": end_time}

            logs = list(self.chat_logs.find(query).sort("sendTime", ASCENDING).limit(record_limit))
            if not logs:
                return "No chat logs found for current session."

            sender_ids = {item.get("sendId") for item in logs}
            users = {
                as_str_id(u.get("_id")): u
                for u in self.users.find({"_id": {"$in": id_in_candidates(list(sender_ids))}})
            }

            lines = [f"Chat logs ({len(logs)} records):", ""]
            for item in logs:
                sender = users.get(item.get("sendId"))
                user_name = sender.get("name", "Unknown") if sender else "Unknown"
                lines.append(f"{user_name}: {item.get('msgContent', '')}")
            return "\n".join(lines)

        @tool
        def summarizeChatLogs() -> str:
            """Summarize group/private chat logs and extract important items."""
            logs = getChatLogs.invoke({"limit": 100})
            if logs.startswith("Cannot get") or logs.startswith("No chat logs"):
                return logs
            return (
                "Please summarize the following chat records and extract key tasks, approvals, and decisions.\n\n"
                f"{logs}"
            )

        @tool
        def getRecentUploadedFiles() -> str:
            """Get recent uploaded files of current user."""
            user_id = get_current_user_id()
            if not user_id:
                return "Cannot get user info."

            files = FileTools.get_uploaded_files(user_id)
            if not files:
                return "No recent uploaded files."

            lines = ["Recent uploaded files:", ""]
            for idx, item in enumerate(files, start=1):
                lines.append(f"{idx}. File name: {item.original_name}")
                lines.append(f"   Path: {item.file_path}")
                lines.append(f"   Upload time: {item.upload_time.strftime('%Y-%m-%d %H:%M:%S')}")
                lines.append("")
            return "\n".join(lines)

        @tool
        def getLatestUploadedFilePath() -> str | None:
            """Get latest uploaded file path for current user."""
            user_id = get_current_user_id()
            if not user_id:
                return None
            files = FileTools.get_uploaded_files(user_id)
            if not files:
                return None
            return files[-1].file_path

        return [
            createTodo,
            findTodos,
            createLeaveApproval,
            createPunchApproval,
            createGoOutApproval,
            findApprovals,
            queryKnowledge,
            updateKnowledge,
            clearKnowledge,
            parseTime,
            getCurrentTime,
            getUserIdByName,
            getChatLogs,
            summarizeChatLogs,
            getRecentUploadedFiles,
            getLatestUploadedFilePath,
        ]

    @staticmethod
    def _format_timestamp(timestamp: int | None) -> str:
        if not timestamp:
            return "not set"
        return datetime.fromtimestamp(int(timestamp)).strftime("%Y-%m-%d %H:%M")

    @staticmethod
    def _looks_like_user_id(value: str) -> bool:
        return bool(re.fullmatch(r"[0-9a-fA-F]{24}", value))

    @staticmethod
    def _todo_status_name(status: int | None) -> str:
        mapping = {
            TodoStatus.PENDING: "Pending",
            TodoStatus.IN_PROGRESS: "In progress",
            TodoStatus.FINISHED: "Finished",
            TodoStatus.CANCELLED: "Cancelled",
            TodoStatus.TIMEOUT: "Timeout",
        }
        return mapping.get(status, "Unknown")

    @staticmethod
    def _approval_type_name(value: int | None) -> str:
        mapping = {
            ApprovalType.UNIVERSAL: "Universal approval",
            ApprovalType.LEAVE: "Leave approval",
            ApprovalType.MAKE_CARD: "Make-card approval",
            ApprovalType.GO_OUT: "Go-out approval",
        }
        return mapping.get(value, "Approval")

    @staticmethod
    def _approval_status_name(value: int | None) -> str:
        mapping = {
            ApprovalStatus.NOT_STARTED: "Not started",
            ApprovalStatus.PROCESSED: "Processing",
            ApprovalStatus.PASS: "Passed",
            ApprovalStatus.REFUSE: "Refused",
            ApprovalStatus.CANCEL: "Canceled",
            ApprovalStatus.AUTO_PASS: "Auto passed",
        }
        return mapping.get(value, "Unknown")

    @staticmethod
    def _leave_type_name(value: int | None) -> str:
        mapping = {
            1: "Personal",
            2: "Compensatory",
            3: "Sick",
            4: "Annual",
            5: "Maternity",
            6: "Paternity",
            7: "Marriage",
            8: "Funeral",
            9: "Breastfeeding",
        }
        return mapping.get(value, "Unknown")

    @staticmethod
    def _parse_time_text(time_text: str) -> datetime | None:
        if not time_text:
            return None

        text = time_text.strip()
        now = datetime.now()

        # 先尝试解析标准时间格式。
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
            try:
                return datetime.strptime(text, fmt)
            except Exception:
                pass

        day_offset = 0
        if "today" in text:
            day_offset = 0
        elif "tomorrow" in text:
            day_offset = 1
        elif "day after tomorrow" in text:
            day_offset = 2

        base = now.replace(hour=0, minute=0, second=0, microsecond=0)

        if re.search(r"^(today|tomorrow|day after tomorrow)$", text):
            return base + timedelta(days=day_offset)

        hour = None
        minute = 0

        m = re.search(r"(\d{1,2}):(\d{2})", text)
        if m:
            hour = int(m.group(1))
            minute = int(m.group(2))
        else:
            m = re.search(r"(\d{1,2})\s*(o'clock|hour)?", text)
            if m:
                hour = int(m.group(1))

        if hour is None:
            return None

        if "afternoon" in text or "evening" in text:
            if hour < 12:
                hour += 12
        if "morning" in text and hour == 12:
            hour = 0

        target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if day_offset:
            target = target + timedelta(days=day_offset)
        return target
