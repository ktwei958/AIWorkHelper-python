from __future__ import annotations

import time
from dataclasses import dataclass

import jwt
from fastapi import Header, HTTPException

from app.config import Settings


IDENTIFY = "aiworkhelper"
AUTHORIZATION = "Authorization"
BEARER_PREFIX = "Bearer "


@dataclass
class JwtTokenProvider:
    settings: Settings

    def generate_token(self, user_id: str) -> str:
        # 在 token 中写入用户标识与过期时间，供后续接口鉴权使用。
        now = int(time.time())
        payload = {
            IDENTIFY: user_id,
            "iat": now,
            "exp": now + self.settings.jwt_expire,
        }
        return jwt.encode(payload, self.settings.jwt_secret, algorithm="HS256")

    def get_user_id_from_token(self, token: str) -> str | None:
        try:
            payload = jwt.decode(token, self.settings.jwt_secret, algorithms=["HS256"])
        except Exception:
            return None
        return payload.get(IDENTIFY)

    def validate_token(self, token: str) -> bool:
        try:
            jwt.decode(token, self.settings.jwt_secret, algorithms=["HS256"])
            return True
        except Exception:
            return False

    def resolve_token(self, bearer_token: str | None) -> str | None:
        # 兼容直接传 token 与 Bearer token 两种请求头格式。
        if not bearer_token:
            return None
        if bearer_token.startswith(BEARER_PREFIX):
            return bearer_token[len(BEARER_PREFIX) :]
        return bearer_token

    def get_expiration_time(self) -> int:
        return int(time.time()) + self.settings.jwt_expire


def build_auth_dependency(jwt_provider: JwtTokenProvider):
    async def get_current_user_id(authorization: str | None = Header(default=None, alias=AUTHORIZATION)) -> str:
        token = jwt_provider.resolve_token(authorization)
        if not token or not jwt_provider.validate_token(token):
            raise HTTPException(status_code=401, detail="unauthorized")
        user_id = jwt_provider.get_user_id_from_token(token)
        if not user_id:
            raise HTTPException(status_code=401, detail="unauthorized")
        return user_id

    return get_current_user_id
