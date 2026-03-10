from __future__ import annotations

import time

import bcrypt
from pymongo.database import Database

from app.auth import JwtTokenProvider
from app.database import as_str_id, id_candidates, id_in_candidates, new_id
from app.exceptions import BusinessException
from app.models import LoginRequest, LoginResponse, UpdatePasswordRequest, UserListRequest, UserListResponse, UserRequest, UserResponse


class UserService:
    def __init__(self, db: Database, jwt_provider: JwtTokenProvider) -> None:
        self.db = db
        self.jwt_provider = jwt_provider
        self.users = db["user"]

    def init_admin_user(self) -> None:
        # 仅在首次启动且管理员不存在时注入默认 root 账号。
        admin = self.users.find_one({"isAdmin": True})
        if admin:
            return

        now = int(time.time())
        self.users.insert_one(
            {
                "_id": new_id(),
                "name": "root",
                "Password": "$2a$10$/UfHc5FZSS.gj7C7uWIOWeTao//mq.OMdmgSpW09AbCopkWPwl59e",
                "status": 0,
                "isAdmin": True,
                "createAt": now,
                "updateAt": now,
            }
        )

    def login(self, request: LoginRequest) -> LoginResponse:
        user = self.users.find_one({"name": request.name})
        if not user:
            raise BusinessException("user does not exist")

        hashed = user.get("Password", "")
        if not bcrypt.checkpw(request.password.encode("utf-8"), hashed.encode("utf-8")):
            raise BusinessException("password incorrect")

        user_id = as_str_id(user.get("_id"))
        # 登录成功即签发 JWT，前端后续请求需放在 Authorization 头中。
        token = self.jwt_provider.generate_token(user_id)
        expire = self.jwt_provider.get_expiration_time()
        return LoginResponse(id=user_id, name=user["name"], token=token, accessExpire=expire, refreshAfter=None)

    def info(self, user_id: str) -> UserResponse:
        user = self.users.find_one({"_id": {"$in": id_candidates(user_id)}})
        if not user:
            raise BusinessException("user does not exist")
        return self._to_response(user)

    def create(self, request: UserRequest) -> None:
        if self.users.find_one({"name": request.name}):
            raise BusinessException("user already exists")

        password = request.password or "123456"
        now = int(time.time())
        self.users.insert_one(
            {
                "_id": new_id(),
                "name": request.name,
                "Password": bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8"),
                "status": request.status if request.status is not None else 1,
                "isAdmin": False,
                "createAt": now,
                "updateAt": now,
            }
        )

    def edit(self, request: UserRequest) -> None:
        if not request.id:
            raise BusinessException("user id cannot be empty")

        user = self.users.find_one({"_id": {"$in": id_candidates(request.id)}})
        if not user:
            raise BusinessException("user does not exist")

        update_doc: dict[str, object] = {"updateAt": int(time.time())}
        if request.name and request.name != user.get("name"):
            existing = self.users.find_one({"name": request.name})
            if existing and as_str_id(existing.get("_id")) != request.id:
                raise BusinessException("username already used")
            update_doc["name"] = request.name

        if request.password:
            update_doc["Password"] = bcrypt.hashpw(request.password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

        if request.status is not None:
            update_doc["status"] = request.status

        self.users.update_one({"_id": user.get("_id")}, {"$set": update_doc})

    def delete(self, user_id: str) -> None:
        result = self.users.delete_one({"_id": {"$in": id_candidates(user_id)}})
        if result.deleted_count == 0:
            raise BusinessException("user does not exist")

    def list(self, request: UserListRequest) -> UserListResponse:
        if request.ids:
            docs = list(self.users.find({"_id": {"$in": id_in_candidates(request.ids)}}))
            return UserListResponse(count=len(docs), data=[self._to_response(doc) for doc in docs])

        if request.name:
            doc = self.users.find_one({"name": request.name})
            if not doc:
                raise BusinessException("user does not exist")
            return UserListResponse(count=1, data=[self._to_response(doc)])

        page = max(1, request.page)
        count = max(1, request.count)
        skip = (page - 1) * count
        docs = list(self.users.find({}).skip(skip).limit(count))
        total = self.users.count_documents({})
        return UserListResponse(count=total, data=[self._to_response(doc) for doc in docs])

    def update_password(self, request: UpdatePasswordRequest) -> None:
        user = self.users.find_one({"_id": {"$in": id_candidates(request.id)}})
        if not user:
            raise BusinessException("user does not exist")

        if not bcrypt.checkpw(request.oldPwd.encode("utf-8"), user.get("Password", "").encode("utf-8")):
            raise BusinessException("old password incorrect")

        self.users.update_one(
            {"_id": user.get("_id")},
            {
                "$set": {
                    "Password": bcrypt.hashpw(request.newPwd.encode("utf-8"), bcrypt.gensalt()).decode("utf-8"),
                    "updateAt": int(time.time()),
                }
            },
        )

    def get_user_id_by_name(self, name: str | None) -> str | None:
        if not name:
            return None
        user = self.users.find_one({"name": name.strip()})
        return as_str_id(user.get("_id")) if user else None

    @staticmethod
    def _to_response(user: dict) -> UserResponse:
        return UserResponse(
            id=as_str_id(user.get("_id")),
            name=user.get("name", ""),
            status=user.get("status"),
            isAdmin=user.get("isAdmin"),
            createAt=user.get("createAt"),
            updateAt=user.get("updateAt"),
        )
