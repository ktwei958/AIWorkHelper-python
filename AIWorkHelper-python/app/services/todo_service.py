from __future__ import annotations

import time
import uuid

from pymongo import DESCENDING
from pymongo.database import Database

from app.database import as_str_id, id_candidates, id_in_candidates, new_id
from app.exceptions import BusinessException
from app.models import (
    FinishTodoRequest,
    TodoInfoResponse,
    TodoListRequest,
    TodoListResponse,
    TodoRecordRequest,
    TodoRecordResponse,
    TodoRequest,
    TodoResponse,
    TodoStatus,
    UserTodoResponse,
)


class TodoService:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.todos = db["todo"]
        self.users = db["user"]

    def info(self, todo_id: str) -> TodoInfoResponse:
        todo = self.todos.find_one({"_id": {"$in": id_candidates(todo_id)}})
        if not todo:
            raise BusinessException("todo does not exist")

        user_ids: set[str] = {todo.get("creatorId")}
        for item in todo.get("executes", []) or []:
            if item.get("userId"):
                user_ids.add(item["userId"])

        user_map = {
            as_str_id(user.get("_id")): user
            for user in self.users.find({"_id": {"$in": id_in_candidates(list(user_ids))}})
        }
        creator = user_map.get(todo.get("creatorId"))
        if not creator:
            raise BusinessException("failed to query user info")

        now = int(time.time())
        todo_status = todo.get("todo_status")
        if todo.get("deadlineAt") and now > todo.get("deadlineAt"):
            todo_status = TodoStatus.TIMEOUT

        execute_ids: list[UserTodoResponse] = []
        for execute in todo.get("executes", []) or []:
            user = user_map.get(execute.get("userId"))
            execute_ids.append(
                UserTodoResponse(
                    id=execute.get("id"),
                    userId=execute.get("userId"),
                    userName=user.get("name", "") if user else "",
                    todoId=todo_id,
                    todoStatus=execute.get("todoStatus"),
                )
            )

        records: list[TodoRecordResponse] = []
        for record in todo.get("records", []) or []:
            record_user = user_map.get(record.get("userId"))
            records.append(
                TodoRecordResponse(
                    todoId=todo_id,
                    userId=record.get("userId"),
                    userName=record_user.get("name", "") if record_user else "",
                    content=record.get("content"),
                    image=record.get("image"),
                    createAt=record.get("createAt"),
                )
            )

        return TodoInfoResponse(
            id=as_str_id(todo.get("_id")),
            creatorId=todo.get("creatorId"),
            creatorName=creator.get("name", ""),
            title=todo.get("title", ""),
            deadlineAt=todo.get("deadlineAt"),
            desc=todo.get("desc"),
            status=todo_status,
            todoStatus=todo_status,
            executeIds=execute_ids,
            records=records,
        )

    def create(self, request: TodoRequest, current_user_id: str) -> str:
        if not current_user_id:
            raise BusinessException("user not logged in")

        execute_ids = request.executeIds or []
        if not execute_ids:
            execute_ids = [current_user_id]

        executes = []
        for execute_id in execute_ids:
            # 每个执行人都单独维护 todoStatus，支持多人协作任务。
            executes.append(
                {
                    "id": str(uuid.uuid4()),
                    "userId": execute_id,
                    "todoStatus": TodoStatus.PENDING,
                }
            )

        records = []
        for record_req in request.records or []:
            records.append(
                {
                    "userId": record_req.userId,
                    "content": record_req.content,
                    "image": record_req.image,
                    "createAt": int(time.time()),
                }
            )

        now = int(time.time())
        todo_id = new_id()
        self.todos.insert_one(
            {
                "_id": todo_id,
                "creatorId": current_user_id,
                "title": request.title,
                "deadlineAt": request.deadlineAt,
                "desc": request.desc,
                "records": records,
                "executes": executes,
                "todo_status": TodoStatus.PENDING,
                "createAt": now,
                "updateAt": now,
            }
        )
        return todo_id

    def edit(self, request: TodoRequest) -> None:
        if not request.id:
            raise BusinessException("todo id cannot be empty")

        todo = self.todos.find_one({"_id": {"$in": id_candidates(request.id)}})
        if not todo:
            raise BusinessException("todo does not exist")

        update_doc = {
            "title": request.title,
            "desc": request.desc,
            "deadlineAt": request.deadlineAt,
            "updateAt": int(time.time()),
        }
        if request.status is not None:
            update_doc["todo_status"] = request.status

        self.todos.update_one({"_id": todo.get("_id")}, {"$set": update_doc})

    def delete(self, todo_id: str, current_user_id: str) -> None:
        if not current_user_id:
            raise BusinessException("user not logged in")

        todo = self.todos.find_one({"_id": {"$in": id_candidates(todo_id)}})
        if not todo:
            raise BusinessException("todo does not exist")
        if todo.get("creatorId") != current_user_id:
            raise BusinessException("you cannot delete this todo")

        self.todos.delete_one({"_id": todo.get("_id")})

    def finish(self, request: FinishTodoRequest) -> None:
        todo = self.todos.find_one({"_id": {"$in": id_candidates(request.todoId)}})
        if not todo:
            raise BusinessException("todo does not exist")

        executes = todo.get("executes", []) or []
        user_found = False
        for execute in executes:
            if execute.get("userId") == request.userId:
                execute["todoStatus"] = TodoStatus.FINISHED
                user_found = True
                break

        if not user_found:
            raise BusinessException("user not in executors")

        is_all_finished = all(execute.get("todoStatus") == TodoStatus.FINISHED for execute in executes)
        todo_status = todo.get("todo_status")
        if is_all_finished:
            # 只有所有执行人都完成，主任务状态才标记为已完成。
            todo_status = TodoStatus.FINISHED

        self.todos.update_one(
            {"_id": todo.get("_id")},
            {
                "$set": {
                    "executes": executes,
                    "todo_status": todo_status,
                    "updateAt": int(time.time()),
                }
            },
        )

    def create_record(self, request: TodoRecordRequest, current_user_id: str) -> None:
        if not current_user_id:
            raise BusinessException("user not logged in")

        todo = self.todos.find_one({"_id": {"$in": id_candidates(request.todoId)}})
        if not todo:
            raise BusinessException("todo does not exist")

        records = todo.get("records", []) or []
        records.append(
            {
                "userId": current_user_id,
                "content": request.content,
                "image": request.image,
                "createAt": int(time.time()),
            }
        )

        self.todos.update_one(
            {"_id": todo.get("_id")},
            {
                "$set": {
                    "records": records,
                    "updateAt": int(time.time()),
                }
            },
        )

    def list(self, request: TodoListRequest, current_user_id: str) -> TodoListResponse:
        if not current_user_id:
            raise BusinessException("user not logged in")

        page = max(1, request.page or 1)
        page_size = max(1, request.count or 10)
        query: dict = {"executes.userId": current_user_id}

        if request.startTime is not None and request.endTime is not None:
            query["createAt"] = {"$gte": request.startTime, "$lte": request.endTime}

        cursor = self.todos.find(query).sort("createAt", DESCENDING).skip((page - 1) * page_size).limit(page_size)
        docs = list(cursor)
        count = self.todos.count_documents(query)

        user_ids: set[str] = set()
        for todo in docs:
            if todo.get("creatorId"):
                user_ids.add(todo["creatorId"])
            for execute in todo.get("executes", []) or []:
                if execute.get("userId"):
                    user_ids.add(execute["userId"])

        user_map = {
            as_str_id(user.get("_id")): user
            for user in self.users.find({"_id": {"$in": id_in_candidates(list(user_ids))}})
        }

        now = int(time.time())
        data: list[TodoResponse] = []
        for todo in docs:
            todo_status = todo.get("todo_status")
            if todo.get("deadlineAt") and now > todo.get("deadlineAt"):
                # 读取列表时动态判定超时，不强依赖离线任务更新状态。
                todo_status = TodoStatus.TIMEOUT

            creator = user_map.get(todo.get("creatorId"), {})
            execute_names: list[str] = []
            for execute in todo.get("executes", []) or []:
                user = user_map.get(execute.get("userId"))
                if user:
                    execute_names.append(user.get("name", ""))

            data.append(
                TodoResponse(
                    id=as_str_id(todo.get("_id")),
                    creatorId=todo.get("creatorId"),
                    creatorName=creator.get("name", ""),
                    title=todo.get("title", ""),
                    deadlineAt=todo.get("deadlineAt"),
                    desc=todo.get("desc"),
                    status=todo_status,
                    todoStatus=todo_status,
                    executeIds=execute_names,
                    createAt=todo.get("createAt"),
                    updateAt=todo.get("updateAt"),
                )
            )

        return TodoListResponse(count=count, data=data)
