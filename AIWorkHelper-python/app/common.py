from __future__ import annotations

from typing import ClassVar, Generic, TypeVar

from pydantic import BaseModel, ConfigDict


T = TypeVar("T")


class Result(BaseModel, Generic[T]):
    model_config = ConfigDict(populate_by_name=True)

    code: int
    data: T | None = None
    msg: str

    SUCCESS: ClassVar[int] = 200
    ERROR: ClassVar[int] = 500
    SUCCESS_MSG: ClassVar[str] = "success"
    ERROR_MSG: ClassVar[str] = "fail"

    @classmethod
    def ok(cls, data: T | None = None, msg: str = SUCCESS_MSG) -> "Result[T]":
        return cls(code=cls.SUCCESS, data=data, msg=msg)

    @classmethod
    def fail(cls, msg: str = ERROR_MSG, code: int = ERROR) -> "Result[None]":
        return cls(code=code, data=None, msg=msg)


class ApiResponse(BaseModel, Generic[T]):
    model_config = ConfigDict(populate_by_name=True)

    code: int
    data: T | None = None
    msg: str

    @classmethod
    def success(cls, data: T | None = None) -> "ApiResponse[T]":
        return cls(code=200, data=data, msg="success")

    @classmethod
    def fail(cls, msg: str = "fail", code: int = 500) -> "ApiResponse[None]":
        return cls(code=code, data=None, msg=msg)
