from __future__ import annotations

import logging
import shutil
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, File, Form, Header, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from langchain_openai import ChatOpenAI

from app.ai.agent_service import AgentService
from app.ai.memory import SummaryBufferChatMemory
from app.ai.pdf_processor import PDFProcessor
from app.ai.tools import AITools, FileTools
from app.ai.vector_store import VectorStoreService
from app.auth import AUTHORIZATION, JwtTokenProvider
from app.common import ApiResponse, Result
from app.config import Settings, get_settings
from app.database import DatabaseManager
from app.exceptions import BusinessException, register_exception_handlers
from app.models import (
    AddDepartmentUserRequest,
    AddGroupMembersRequest,
    ApprovalListRequest,
    ApprovalRequest,
    ChatRequest,
    ChatResponse,
    CreateGroupRequest,
    DepartmentRequest,
    DisposeRequest,
    FileResponse,
    FinishTodoRequest,
    LoginRequest,
    RemoveDepartmentUserRequest,
    SetDepartmentUsersRequest,
    TodoListRequest,
    TodoRecordRequest,
    TodoRequest,
    UpdatePasswordRequest,
    UserListRequest,
    UserRequest,
)
from app.services.approval_service import ApprovalService
from app.services.chat_service import ChatService
from app.services.department_service import DepartmentService
from app.services.group_service import GroupService
from app.services.legacy_ai_service import LegacyAIService
from app.services.todo_service import TodoService
from app.services.user_service import UserService
from app.websocket_manager import WebSocketManager

LOG_FORMAT = "%(asctime)s [%(processName)s:%(threadName)s] %(levelname)s %(name)s - %(message)s"
if not logging.getLogger().handlers:
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)

LOGGER = logging.getLogger("aiworkhelper.api")


def _mask_secret(secret: str) -> str:
    value = (secret or "").strip()
    if not value:
        return "(empty)"
    if len(value) <= 10:
        return "***"
    return f"{value[:6]}...{value[-4:]}"


def _truncate_text(text: str | None, max_len: int = 200) -> str:
    if not text:
        return ""
    value = text.strip()
    if len(value) <= max_len:
        return value
    return f"{value[:max_len]}...(truncated:{len(value) - max_len})"


def _build_common_dependencies(app: FastAPI):
    # 依赖函数统一从 app.state 取实例，避免使用全局单例并方便测试替换。
    async def get_current_user_id(
        request: Request,
        authorization: str | None = Header(default=None, alias=AUTHORIZATION),
    ) -> str:
        jwt_provider: JwtTokenProvider = request.app.state.jwt_provider
        token = jwt_provider.resolve_token(authorization)
        if not token or not jwt_provider.validate_token(token):
            raise BusinessException("unauthorized", code=401)
        user_id = jwt_provider.get_user_id_from_token(token)
        if not user_id:
            raise BusinessException("unauthorized", code=401)
        return user_id

    def get_services(request: Request):
        return request.app.state.services

    return get_current_user_id, get_services


def create_app() -> FastAPI:
    settings: Settings = get_settings()
    app = FastAPI(title=settings.app_name, docs_url="/docs", redoc_url="/redoc")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Authorization", "websocket"],
    )

    register_exception_handlers(app)

    app.state.settings = settings
    app.state.jwt_provider = JwtTokenProvider(settings)

    get_current_user_id, get_services = _build_common_dependencies(app)

    @app.on_event("startup")
    async def startup() -> None:
        LOGGER.info(
            "应用启动中: app=%s, host=%s, httpPort=%s, wsPort=%s",
            settings.app_name,
            settings.server_host,
            settings.server_port,
            settings.websocket_port,
        )
        LOGGER.info(
            "DashScope配置: keySource=%s, key=%s, baseUrl=%s, chatModel=%s, embeddingModel=%s",
            settings._dashscope_api_key_source,
            _mask_secret(settings.dashscope_api_key),
            settings.dashscope_base_url,
            settings.dashscope_chat_model,
            settings.dashscope_embedding_model,
        )
        db_manager = DatabaseManager(settings)
        db_manager.ensure_indexes()

        # 业务服务统一在启动时构建，运行期通过依赖注入复用。
        user_service = UserService(db_manager.db, app.state.jwt_provider)
        todo_service = TodoService(db_manager.db)
        approval_service = ApprovalService(db_manager.db)
        department_service = DepartmentService(db_manager.db)
        group_service = GroupService(db_manager.db)
        chat_service = ChatService(db_manager.db)
        legacy_ai_service = LegacyAIService()

        pdf_processor = PDFProcessor()
        vector_store_service = VectorStoreService(settings, db_manager.redis)

        summary_model = ChatOpenAI(
            model=settings.dashscope_chat_model,
            temperature=settings.dashscope_chat_temperature,
            api_key=settings.dashscope_api_key or "EMPTY",
            base_url=settings.dashscope_base_url,
        )
        memory = SummaryBufferChatMemory(summary_model, settings.ai_memory_max_token_limit)

        tools = AITools(
            db=db_manager.db,
            user_service=user_service,
            todo_service=todo_service,
            approval_service=approval_service,
            vector_store_service=vector_store_service,
            pdf_processor=pdf_processor,
        ).build()

        agent_service = AgentService(settings, tools, memory)
        chat_service.bind_agent_service(agent_service)

        ws_manager = WebSocketManager(app.state.jwt_provider, chat_service, group_service)

        # 将核心组件放入 app.state，HTTP/WS 两个进程都可按同一方式取用。
        app.state.db_manager = db_manager
        app.state.ws_manager = ws_manager
        app.state.services = {
            "user": user_service,
            "todo": todo_service,
            "approval": approval_service,
            "department": department_service,
            "group": group_service,
            "chat": chat_service,
            "legacy_ai": legacy_ai_service,
            "pdf": pdf_processor,
            "vector": vector_store_service,
            "memory": memory,
        }

        user_service.init_admin_user()
        LOGGER.info("应用启动完成: app=%s", settings.app_name)

    @app.on_event("shutdown")
    async def shutdown() -> None:
        db_manager: DatabaseManager = app.state.db_manager
        db_manager.close()
        LOGGER.info("应用已关闭: app=%s", settings.app_name)

    user_router = APIRouter(prefix="/v1/user", tags=["user"])

    @user_router.post("/login")
    async def user_login(payload: LoginRequest, services=Depends(get_services)):
        result = services["user"].login(payload)
        return Result.ok(result)

    @user_router.post("")
    async def user_create(payload: UserRequest, _: str = Depends(get_current_user_id), services=Depends(get_services)):
        services["user"].create(payload)
        return Result.ok()

    @user_router.put("")
    async def user_edit(payload: UserRequest, _: str = Depends(get_current_user_id), services=Depends(get_services)):
        services["user"].edit(payload)
        return Result.ok()

    @user_router.delete("/{user_id}")
    async def user_delete(user_id: str, _: str = Depends(get_current_user_id), services=Depends(get_services)):
        services["user"].delete(user_id)
        return Result.ok()

    @user_router.get("/list")
    async def user_list(
        ids: list[str] | None = Query(default=None),
        name: str | None = Query(default=None),
        page: int = Query(default=1),
        count: int = Query(default=10),
        _: str = Depends(get_current_user_id),
        services=Depends(get_services),
    ):
        request_model = UserListRequest(ids=ids, name=name, page=page, count=count)
        return Result.ok(services["user"].list(request_model))

    @user_router.post("/password")
    async def user_update_password(
        payload: UpdatePasswordRequest,
        _: str = Depends(get_current_user_id),
        services=Depends(get_services),
    ):
        services["user"].update_password(payload)
        return Result.ok()

    @user_router.get("/{user_id}")
    async def user_info(user_id: str, _: str = Depends(get_current_user_id), services=Depends(get_services)):
        return Result.ok(services["user"].info(user_id))

    todo_router = APIRouter(prefix="/v1/todo", tags=["todo"])

    @todo_router.post("")
    async def todo_create(payload: TodoRequest, user_id: str = Depends(get_current_user_id), services=Depends(get_services)):
        todo_id = services["todo"].create(payload, current_user_id=user_id)
        return Result.ok(todo_id)

    @todo_router.put("")
    async def todo_edit(payload: TodoRequest, _: str = Depends(get_current_user_id), services=Depends(get_services)):
        services["todo"].edit(payload)
        return Result.ok()

    @todo_router.delete("/{todo_id}")
    async def todo_delete(todo_id: str, user_id: str = Depends(get_current_user_id), services=Depends(get_services)):
        services["todo"].delete(todo_id, current_user_id=user_id)
        return Result.ok()

    @todo_router.post("/finish")
    async def todo_finish(payload: FinishTodoRequest, _: str = Depends(get_current_user_id), services=Depends(get_services)):
        services["todo"].finish(payload)
        return Result.ok()

    @todo_router.post("/record")
    async def todo_record(payload: TodoRecordRequest, user_id: str = Depends(get_current_user_id), services=Depends(get_services)):
        services["todo"].create_record(payload, current_user_id=user_id)
        return Result.ok()

    @todo_router.get("/list")
    async def todo_list(
        id: str | None = Query(default=None),
        userId: str | None = Query(default=None),
        page: int = Query(default=1),
        count: int = Query(default=10),
        startTime: int | None = Query(default=None),
        endTime: int | None = Query(default=None),
        current_user_id: str = Depends(get_current_user_id),
        services=Depends(get_services),
    ):
        request_model = TodoListRequest(
            id=id,
            userId=userId,
            page=page,
            count=count,
            startTime=startTime,
            endTime=endTime,
        )
        return Result.ok(services["todo"].list(request_model, current_user_id=current_user_id))

    @todo_router.get("/{todo_id}")
    async def todo_info(todo_id: str, _: str = Depends(get_current_user_id), services=Depends(get_services)):
        return Result.ok(services["todo"].info(todo_id))

    approval_router = APIRouter(prefix="/v1/approval", tags=["approval"])

    @approval_router.post("")
    async def approval_create(payload: ApprovalRequest, user_id: str = Depends(get_current_user_id), services=Depends(get_services)):
        approval_id = services["approval"].create(payload, current_user_id=user_id)
        return Result.ok(approval_id)

    @approval_router.put("/dispose")
    async def approval_dispose(payload: DisposeRequest, user_id: str = Depends(get_current_user_id), services=Depends(get_services)):
        services["approval"].dispose(payload, current_user_id=user_id)
        return Result.ok()

    @approval_router.get("/list")
    async def approval_list(
        userId: str | None = Query(default=None),
        type: int | None = Query(default=None),
        page: int = Query(default=1),
        count: int = Query(default=10),
        current_user_id: str = Depends(get_current_user_id),
        services=Depends(get_services),
    ):
        request_model = ApprovalListRequest(userId=userId, type=type, page=page, count=count)
        return Result.ok(services["approval"].list(request_model, current_user_id=current_user_id))

    @approval_router.get("/{approval_id}")
    async def approval_info(approval_id: str, _: str = Depends(get_current_user_id), services=Depends(get_services)):
        return Result.ok(services["approval"].info(approval_id))

    dep_router = APIRouter(prefix="/v1/dep", tags=["department"])

    @dep_router.get("/soa")
    async def dep_soa(_: str = Depends(get_current_user_id), services=Depends(get_services)):
        return Result.ok(services["department"].soa())

    @dep_router.get("/{dep_id}")
    async def dep_info(dep_id: str, _: str = Depends(get_current_user_id), services=Depends(get_services)):
        return Result.ok(services["department"].info(dep_id))

    @dep_router.post("")
    async def dep_create(payload: DepartmentRequest, _: str = Depends(get_current_user_id), services=Depends(get_services)):
        services["department"].create(payload)
        return Result.ok()

    @dep_router.put("")
    async def dep_edit(payload: DepartmentRequest, _: str = Depends(get_current_user_id), services=Depends(get_services)):
        services["department"].edit(payload)
        return Result.ok()

    @dep_router.delete("/{dep_id}")
    async def dep_delete(dep_id: str, _: str = Depends(get_current_user_id), services=Depends(get_services)):
        services["department"].delete(dep_id)
        return Result.ok()

    @dep_router.post("/user")
    async def dep_set_users(
        payload: SetDepartmentUsersRequest,
        _: str = Depends(get_current_user_id),
        services=Depends(get_services),
    ):
        services["department"].set_department_users(payload)
        return Result.ok()

    @dep_router.post("/user/add")
    async def dep_add_user(
        payload: AddDepartmentUserRequest,
        _: str = Depends(get_current_user_id),
        services=Depends(get_services),
    ):
        services["department"].add_department_user(payload)
        return Result.ok()

    @dep_router.delete("/user/remove")
    async def dep_remove_user(
        payload: RemoveDepartmentUserRequest,
        _: str = Depends(get_current_user_id),
        services=Depends(get_services),
    ):
        services["department"].remove_department_user(payload)
        return Result.ok()

    @dep_router.get("/user/{user_id}")
    async def dep_user_info(user_id: str, _: str = Depends(get_current_user_id), services=Depends(get_services)):
        return Result.ok(services["department"].department_user_info(user_id))

    group_router = APIRouter(prefix="/v1/group", tags=["group"])

    @group_router.post("/create")
    async def group_create(payload: CreateGroupRequest, user_id: str = Depends(get_current_user_id), services=Depends(get_services)):
        services["group"].add_member(payload.groupId, user_id)
        services["group"].add_members(payload.groupId, payload.memberIds)
        return Result.ok()

    @group_router.get("/{group_id}/members")
    async def group_members(group_id: str, _: str = Depends(get_current_user_id), services=Depends(get_services)):
        return Result.ok(services["group"].get_group_member_ids(group_id))

    @group_router.post("/members/add")
    async def group_add_members(payload: AddGroupMembersRequest, _: str = Depends(get_current_user_id), services=Depends(get_services)):
        services["group"].add_members(payload.groupId, payload.memberIds)
        return Result.ok()

    @group_router.delete("/{group_id}/members/{user_id}")
    async def group_remove_member(group_id: str, user_id: str, _: str = Depends(get_current_user_id), services=Depends(get_services)):
        services["group"].remove_member(group_id, user_id)
        return Result.ok()

    @group_router.get("/{group_id}/members/{user_id}/exists")
    async def group_member_exists(group_id: str, user_id: str, _: str = Depends(get_current_user_id), services=Depends(get_services)):
        return Result.ok(services["group"].is_member(group_id, user_id))

    @group_router.get("/{group_id}/count")
    async def group_count(group_id: str, _: str = Depends(get_current_user_id), services=Depends(get_services)):
        return Result.ok(services["group"].get_member_count(group_id))

    chat_router = APIRouter(prefix="/v1/chat", tags=["chat"])

    @chat_router.post("")
    async def ai_chat(payload: ChatRequest, user_id: str = Depends(get_current_user_id), services=Depends(get_services)):
        LOGGER.info(
            "收到AI聊天请求: userId=%s, chatType=%s, relationId=%s, startTime=%s, endTime=%s, prompts=%s",
            user_id,
            payload.chatType,
            payload.relationId,
            payload.startTime,
            payload.endTime,
            _truncate_text(payload.prompts, 300),
        )
        try:
            ai_response = services["chat"].handle_ai_chat(
                user_id=user_id,
                content=payload.prompts or "",
                relation_id=payload.relationId,
                start_time=payload.startTime,
                end_time=payload.endTime,
            )
            LOGGER.info(
                "AI聊天响应完成: userId=%s, relationId=%s, responseLength=%s",
                user_id,
                payload.relationId,
                len(ai_response) if ai_response else 0,
            )
            response = ChatResponse(chatType=payload.chatType if payload.chatType is not None else 0, data=ai_response)
            return ApiResponse.success(response)
        except Exception as exc:
            LOGGER.exception("AI聊天处理异常: userId=%s, relationId=%s", user_id, payload.relationId)
            return ApiResponse.fail(f"AI service unavailable: {exc}")

    upload_router = APIRouter(prefix="/v1/upload", tags=["upload"])

    @upload_router.post("/file")
    async def upload_file(
        request: Request,
        file: UploadFile = File(...),
        chat: str | None = Form(default=None),
        user_id: str = Depends(get_current_user_id),
        services=Depends(get_services),
    ):
        if not file.filename:
            raise BusinessException("uploaded file cannot be empty")

        settings: Settings = request.app.state.settings
        # 按配置目录落盘上传文件；目录不存在则自动创建。
        save_prefix = settings.upload_save_path if settings.upload_save_path.endswith("/") else f"{settings.upload_save_path}/"
        upload_dir = Path(save_prefix)
        upload_dir.mkdir(parents=True, exist_ok=True)

        extension = Path(file.filename).suffix
        filename = f"{uuid.uuid4().hex}{extension}"
        target = upload_dir / filename

        with target.open("wb") as output:
            shutil.copyfileobj(file.file, output)

        file_path = f"{save_prefix}{filename}"
        response = FileResponse(host=settings.upload_host, file=file_path, filename=filename)

        if chat:
            # 当上传来自聊天场景时，同时记录文件记忆与聊天日志，便于 AI 后续检索文件。
            FileTools.save_uploaded_file(user_id, file_path, file.filename)
            now = int(datetime.now().timestamp())
            services["chat"].chat_logs.insert_one(
                {
                    "conversationId": chat,
                    "sendId": user_id,
                    "recvId": "",
                    "chatType": 1,
                    "msgContent": f'File "{file.filename}" uploaded successfully, path: {file_path}',
                    "sendTime": now,
                    "createAt": now,
                    "updateAt": now,
                }
            )
            services["legacy_ai"].add_message_to_history(user_id, "user", f"Uploaded file path: {file_path}")

        return Result.ok(response)

    @upload_router.post("/multiplefiles")
    async def upload_multiple_files(_: str = Depends(get_current_user_id)):
        raise BusinessException("multiple files upload is not implemented yet")

    debug_router = APIRouter(prefix="/api/debug/memory", tags=["debug"])

    @debug_router.get("/session/{conversation_id}")
    async def debug_session(
        conversation_id: str,
        _: str = Depends(get_current_user_id),
        services=Depends(get_services),
    ):
        return services["memory"].get_debug_info(conversation_id)

    @debug_router.get("/sessions")
    async def debug_sessions(_: str = Depends(get_current_user_id), services=Depends(get_services)):
        return {
            "sessionCount": services["memory"].get_session_count(),
            "sessions": services["memory"].get_all_debug_info(),
        }

    @debug_router.delete("/session/{conversation_id}")
    async def debug_clear_session(
        conversation_id: str,
        _: str = Depends(get_current_user_id),
        services=Depends(get_services),
    ):
        services["memory"].clear(conversation_id)
        return {"success": True, "message": f"session cleared: {conversation_id}"}

    @debug_router.delete("/sessions")
    async def debug_clear_sessions(_: str = Depends(get_current_user_id), services=Depends(get_services)):
        services["memory"].clear_all()
        return {"success": True, "message": "all sessions cleared"}

    diag_router = APIRouter(prefix="/api/knowledge/diag", tags=["knowledge"])

    @diag_router.get("/status")
    async def knowledge_status(services=Depends(get_services)):
        try:
            return {"size": services["vector"].size(), "status": "ok"}
        except Exception as exc:
            return {"status": "error", "error": str(exc)}

    @diag_router.get("/search")
    async def knowledge_search(query: str = Query(...), services=Depends(get_services)):
        result = {"query": query}
        try:
            size = services["vector"].size()
            result["vectorStoreSize"] = size
            if size == 0:
                result["status"] = "empty"
                result["message"] = "vector store is empty"
                return result

            docs = services["vector"].search_similar(query, 3)
            result["resultCount"] = len(docs)
            if not docs:
                result["status"] = "no_results"
                result["message"] = "no search results"
            else:
                result["status"] = "ok"
                result["documents"] = [
                    {
                        "id": doc.id,
                        "source": doc.source,
                        "chunkIndex": doc.chunk_index,
                        "contentPreview": doc.content[:200],
                    }
                    for doc in docs
                ]
        except Exception as exc:
            result["status"] = "error"
            result["error"] = str(exc)
        return result

    @diag_router.post("/clear")
    async def knowledge_clear(services=Depends(get_services)):
        try:
            size_before = services["vector"].size()
            services["vector"].clear()
            return {
                "status": "ok",
                "sizeBefore": size_before,
                "sizeAfter": services["vector"].size(),
            }
        except Exception as exc:
            return {"status": "error", "error": str(exc)}

    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket):
        manager: WebSocketManager = websocket.app.state.ws_manager
        # connect() 内部会完成 token 校验；失败则关闭连接。
        user_id = await manager.connect(websocket)
        if not user_id:
            await websocket.close(code=1008)
            return

        try:
            while True:
                payload = await websocket.receive_text()
                await manager.handle_message(websocket, payload)
        except WebSocketDisconnect:
            await manager.disconnect(websocket)
        except Exception:
            LOGGER.exception("WebSocket处理异常: userId=%s", user_id)
            await manager.disconnect(websocket)

    app.include_router(user_router)
    app.include_router(todo_router)
    app.include_router(approval_router)
    app.include_router(dep_router)
    app.include_router(group_router)
    app.include_router(chat_router)
    app.include_router(upload_router)
    app.include_router(debug_router)
    app.include_router(diag_router)

    @app.get("/actuator/health")
    async def health():
        return {"status": "UP"}

    @app.get("/actuator/info")
    async def info():
        return {"app": settings.app_name}

    @app.get("/")
    async def index():
        return JSONResponse({"message": "AIWorkHelper Python API"})

    return app


app = create_app()
