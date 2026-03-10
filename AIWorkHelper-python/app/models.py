from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class BaseSchema(BaseModel):
    # 允许使用 alias 字段名，并忽略多余字段，兼容前后端字段差异。
    model_config = ConfigDict(populate_by_name=True, extra="ignore")


# ===== 业务常量（与 Java 版枚举值保持一致）=====
class ApprovalOptionType:
    SUBMIT = 1
    AUDIT = 2


class ApprovalStatus:
    NOT_STARTED = 0
    PROCESSED = 1
    PASS = 2
    REFUSE = 3
    CANCEL = 4
    AUTO_PASS = 5


class ApprovalType:
    UNIVERSAL = 1
    LEAVE = 2
    MAKE_CARD = 3
    GO_OUT = 4


class ChatType:
    GROUP = 1
    SINGLE = 2


class TimeFormatType:
    HOUR = 1
    DAY = 2


class TodoStatus:
    PENDING = 1
    IN_PROGRESS = 2
    FINISHED = 3
    CANCELLED = 4
    TIMEOUT = 5


class WorkCheckType:
    ON_WORK = 1
    OFF_WORK = 2


class LeaveType:
    MATTER = 1
    REST = 2
    FALL = 3
    ANNUAL = 4
    MATERNITY = 5
    PATERNITY = 6
    MARRIAGE = 7
    FUNERAL = 8
    BREASTFEEDING = 9


# ===== 业务子结构（会被请求/响应复用）=====
class MakeCard(BaseSchema):
    date: int | None = None
    reason: str | None = None
    day: int | None = None
    # 兼容 Java 字段名 workCheckType。
    checkType: int | None = Field(default=None, alias="workCheckType")


class Leave(BaseSchema):
    type: int | None = None
    startTime: int | None = None
    endTime: int | None = None
    reason: str | None = None
    timeType: int | None = None
    duration: float | None = None


class GoOut(BaseSchema):
    startTime: int | None = None
    endTime: int | None = None
    duration: float | None = None
    reason: str | None = None


class Approver(BaseSchema):
    userId: str | None = None
    userName: str | None = None
    status: int | None = None
    reason: str | None = None


class TodoRecordResponse(BaseSchema):
    todoId: str | None = None
    userId: str | None = None
    userName: str | None = None
    content: str | None = None
    image: str | None = None
    createAt: int | None = None


class UserTodoResponse(BaseSchema):
    id: str | None = None
    userId: str | None = None
    userName: str | None = None
    todoId: str | None = None
    todoStatus: int | None = None


# ===== 请求模型（Request DTO）=====
class LoginRequest(BaseSchema):
    name: str
    password: str


class UserRequest(BaseSchema):
    id: str | None = None
    name: str
    password: str | None = None
    status: int | None = None


class UpdatePasswordRequest(BaseSchema):
    id: str
    oldPwd: str
    newPwd: str


class UserListRequest(BaseSchema):
    ids: list[str] | None = None
    name: str | None = None
    page: int = 1
    count: int = 10


class TodoRequest(BaseSchema):
    id: str | None = None
    title: str
    deadlineAt: int | None = None
    desc: str | None = None
    executeIds: list[str] | None = None
    status: int | None = None
    records: list[TodoRecordResponse] | None = None


class FinishTodoRequest(BaseSchema):
    userId: str
    todoId: str


class TodoRecordRequest(BaseSchema):
    todoId: str
    content: str
    image: str | None = None


class TodoListRequest(BaseSchema):
    id: str | None = None
    userId: str | None = None
    page: int = 1
    count: int = 10
    startTime: int | None = None
    endTime: int | None = None


class ApprovalRequest(BaseSchema):
    id: str | None = None
    type: int
    title: str | None = None
    abstract_: str | None = Field(default=None, alias="abstract")
    reason: str | None = None
    approverIds: list[str] | None = None
    copyPersonIds: list[str] | None = None
    makeCard: MakeCard | None = None
    leave: Leave | None = None
    goOut: GoOut | None = None


class ApprovalListRequest(BaseSchema):
    userId: str | None = None
    type: int | None = None
    page: int = 1
    count: int = 10


class DisposeRequest(BaseSchema):
    approvalId: str
    status: int
    reason: str | None = None


class DepartmentRequest(BaseSchema):
    id: str | None = None
    name: str
    parentId: str | None = None
    level: int | None = None
    leaderId: str


class SetDepartmentUsersRequest(BaseSchema):
    depId: str
    userIds: list[str]


class AddDepartmentUserRequest(BaseSchema):
    depId: str
    userId: str


class RemoveDepartmentUserRequest(BaseSchema):
    depId: str
    userId: str


class ChatRequest(BaseSchema):
    prompts: str | None = None
    chatType: int | None = None
    relationId: str | None = None
    startTime: int | None = None
    endTime: int | None = None


class CreateGroupRequest(BaseSchema):
    groupId: str
    groupName: str
    memberIds: list[str]


class AddGroupMembersRequest(BaseSchema):
    groupId: str
    memberIds: list[str]


# ===== 响应模型（Response DTO）=====
class LoginResponse(BaseSchema):
    id: str
    name: str
    token: str
    accessExpire: int
    refreshAfter: int | None = None


class UserResponse(BaseSchema):
    id: str
    name: str
    status: int | None = None
    isAdmin: bool | None = None
    createAt: int | None = None
    updateAt: int | None = None


class UserListResponse(BaseSchema):
    count: int
    data: list[UserResponse]


class TodoResponse(BaseSchema):
    id: str
    creatorId: str
    creatorName: str | None = None
    title: str
    deadlineAt: int | None = None
    desc: str | None = None
    status: int | None = None
    todoStatus: int | None = None
    executeIds: list[str] | None = None
    records: list[TodoRecordResponse] | None = None
    createAt: int | None = None
    updateAt: int | None = None


class TodoInfoResponse(BaseSchema):
    id: str
    creatorId: str
    creatorName: str | None = None
    title: str
    deadlineAt: int | None = None
    desc: str | None = None
    status: int | None = None
    todoStatus: int | None = None
    executeIds: list[UserTodoResponse] | None = None
    records: list[TodoRecordResponse] | None = None


class TodoListResponse(BaseSchema):
    count: int
    data: list[TodoResponse]


class ApprovalListItemResponse(BaseSchema):
    id: str
    no: str | None = None
    type: int | None = None
    status: int | None = None
    title: str | None = None
    # 对外字段名保持为 abstract，内部使用 abstract_ 避免关键字冲突。
    abstract_: str | None = Field(default=None, alias="abstract")
    createId: str | None = None
    participatingId: str | None = None
    createAt: int | None = None
    leave: Leave | None = None
    makeCard: MakeCard | None = None
    goOut: GoOut | None = None


class ApprovalListResponse(BaseSchema):
    count: int
    data: list[ApprovalListItemResponse]


class ApprovalResponse(BaseSchema):
    id: str
    user: Approver | None = None
    no: str | None = None
    type: int | None = None
    status: int | None = None
    title: str | None = None
    # 同上：内部 abstract_，外部序列化为 abstract。
    abstract_: str | None = Field(default=None, alias="abstract")
    reason: str | None = None
    approver: Approver | None = None
    approvers: list[Approver] | None = None
    copyPersons: list[Approver] | None = None
    finishAt: int | None = None
    finishDay: int | None = None
    finishMonth: int | None = None
    finishYeas: int | None = None
    makeCard: MakeCard | None = None
    leave: Leave | None = None
    goOut: GoOut | None = None
    updateAt: int | None = None
    createAt: int | None = None


class DepartmentUserResponse(BaseSchema):
    id: str
    # 保持对外字段与历史接口一致：user / dep。
    userId: str = Field(alias="user")
    depId: str = Field(alias="dep")
    userName: str | None = None


class DepartmentResponse(BaseSchema):
    id: str
    name: str
    parentId: str | None = None
    parentPath: str | None = None
    level: int | None = None
    leaderId: str | None = None
    leader: str | None = None
    count: int | None = None
    users: list[DepartmentUserResponse] | None = None
    child: list["DepartmentResponse"] | None = None


class DepartmentTreeResponse(BaseSchema):
    child: list[DepartmentResponse]


class ChatResponse(BaseSchema):
    chatType: int
    data: Any


class FileResponse(BaseSchema):
    host: str
    file: str
    filename: str


class GroupResponse(BaseSchema):
    groupId: str
    groupName: str
    memberIds: list[str]
    creatorId: str | None = None
    createAt: int | None = None


class ChatMessage(BaseSchema):
    conversationId: str | None = None
    recvId: str | None = None
    sendId: str | None = None
    chatType: int | None = None
    content: str | None = None
    contentType: int | None = 1

# 处理 DepartmentResponse 的前向引用（child 字段引用自身类型）。
DepartmentResponse.model_rebuild()

