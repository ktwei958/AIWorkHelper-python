from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.common import Result


class BusinessException(Exception):
    def __init__(self, message: str, code: int = 500) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def register_exception_handlers(app: FastAPI) -> None:
    # 项目约定：即使失败也返回 HTTP 200，真实业务状态放在 body 的 code 字段。
    # 这样可保持与旧版前端统一的响应解析逻辑。
    @app.exception_handler(BusinessException)
    async def handle_business_exception(_: Request, exc: BusinessException) -> JSONResponse:
        return JSONResponse(status_code=200, content=Result.fail(exc.message, code=exc.code).model_dump())

    @app.exception_handler(RequestValidationError)
    async def handle_validation_exception(_: Request, exc: RequestValidationError) -> JSONResponse:
        # 聚合 FastAPI 参数校验错误，返回更可读的提示信息。
        messages = []
        for item in exc.errors():
            msg = item.get("msg")
            if msg:
                messages.append(msg)
        message = ", ".join(messages) if messages else "invalid request"
        return JSONResponse(status_code=200, content=Result.fail(message).model_dump())

    @app.exception_handler(HTTPException)
    async def handle_http_exception(_: Request, exc: HTTPException) -> JSONResponse:
        # 透传 HTTPException 的 status_code 到业务 code。
        detail = str(exc.detail) if exc.detail else "request failed"
        return JSONResponse(status_code=200, content=Result.fail(detail, code=exc.status_code).model_dump())

    @app.exception_handler(Exception)
    async def handle_unknown_exception(_: Request, exc: Exception) -> JSONResponse:
        # 兜底未知异常，避免泄露堆栈给前端。
        message = str(exc) if str(exc) else "internal server error"
        return JSONResponse(status_code=200, content=Result.fail(message, code=500).model_dump())
