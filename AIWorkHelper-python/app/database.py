from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import redis
from bson import ObjectId
from pymongo import ASCENDING, MongoClient
from pymongo.database import Database

from app.config import Settings


@dataclass
class DatabaseManager:
    settings: Settings

    def __post_init__(self) -> None:
        # 统一在启动阶段初始化 Mongo 与 Redis 连接，供全局复用。
        self.mongo_client = MongoClient(self.settings.mongodb_uri)
        self.db: Database = self.mongo_client[self.settings.mongodb_database]
        self.redis = redis.Redis(
            host=self.settings.redis_host,
            port=self.settings.redis_port,
            db=self.settings.redis_db,
            password=self.settings.redis_password,
            decode_responses=False,
        )

    def ensure_indexes(self) -> None:
        # 启动时补齐关键索引，避免高频查询与唯一约束缺失。
        self.db["user"].create_index([("name", ASCENDING)], unique=True)
        self.db["group_member"].create_index([("groupId", ASCENDING), ("userId", ASCENDING)], unique=True)
        self.db["chat_log"].create_index([("conversationId", ASCENDING)])

    def close(self) -> None:
        self.mongo_client.close()
        try:
            self.redis.close()
        except Exception:
            pass


def new_id() -> str:
    return str(ObjectId())


def as_str_id(value: Any) -> Any:
    if isinstance(value, ObjectId):
        return str(value)
    return value


def id_candidates(value: Any) -> list[Any]:
    # 兼容字符串 id 与 ObjectId 两种形态，避免查询时类型不匹配。
    if value is None:
        return []
    if isinstance(value, ObjectId):
        return [value, str(value)]
    candidates: list[Any] = [value]
    if isinstance(value, str) and ObjectId.is_valid(value):
        object_id = ObjectId(value)
        if object_id not in candidates:
            candidates.append(object_id)
    return candidates


def id_in_candidates(values: list[Any] | tuple[Any, ...] | set[Any]) -> list[Any]:
    expanded: list[Any] = []
    for value in values:
        for candidate in id_candidates(value):
            if candidate not in expanded:
                expanded.append(candidate)
    return expanded


def normalize_doc(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    if doc is None:
        return None
    data = dict(doc)
    if "_id" in data:
        # 对外统一使用 id 字段，屏蔽 Mongo 的 _id 细节。
        data["id"] = str(data.pop("_id"))
    return data


def normalize_docs(docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [normalize_doc(doc) for doc in docs if doc is not None]


def to_mongo_id(doc_id: str) -> str:
    return doc_id
