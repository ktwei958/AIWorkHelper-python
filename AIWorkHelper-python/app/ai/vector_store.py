from __future__ import annotations

import struct
import uuid
from dataclasses import dataclass

import redis
from langchain_openai import OpenAIEmbeddings
from redis.exceptions import ResponseError

from app.ai.pdf_processor import DocumentChunk
from app.config import Settings


@dataclass
class StoredDocument:
    id: str
    content: str
    source: str | None = None
    chunk_index: int = 0


class VectorStoreService:
    def __init__(self, settings: Settings, redis_client: redis.Redis) -> None:
        self.settings = settings
        self.redis = redis_client
        self.index_name = settings.vector_index_name
        self.doc_prefix = settings.vector_doc_prefix
        self.vector_dim = settings.vector_dimension
        self.embeddings = OpenAIEmbeddings(
            model=settings.dashscope_embedding_model,
            api_key=settings.dashscope_api_key or "EMPTY",
            base_url=settings.dashscope_base_url,
        )
        # 启动时确保索引存在，不要求调用方手动建表。
        self.create_index_if_not_exists()

    def create_index_if_not_exists(self) -> None:
        try:
            self.redis.execute_command("FT.INFO", self.index_name)
            return
        except ResponseError:
            pass
        try:
            self.redis.execute_command(
                "FT.CREATE",
                self.index_name,
                "ON",
                "HASH",
                "PREFIX",
                "1",
                self.doc_prefix,
                "SCHEMA",
                "content",
                "TEXT",
                "source",
                "TEXT",
                "page",
                "NUMERIC",
                "content_vector",
                "VECTOR",
                "FLAT",
                "6",
                "TYPE",
                "FLOAT32",
                "DIM",
                str(self.vector_dim),
                "DISTANCE_METRIC",
                "COSINE",
            )
        except Exception:
            # Redis 未安装 RediSearch 时，不阻断服务启动。
            return

    def add_documents(self, chunks: list[DocumentChunk]) -> None:
        if not chunks:
            return
        source = chunks[0].source
        # 同一个 source 每次全量覆盖，避免旧向量残留干扰检索结果。
        self.delete_by_source(source)

        pipe = self.redis.pipeline(transaction=False)
        for chunk in chunks:
            vector = self.embeddings.embed_query(chunk.content)
            vector_bytes = struct.pack(f"<{len(vector)}f", *vector)
            doc_id = f"{self.doc_prefix}{uuid.uuid4()}"
            pipe.hset(
                doc_id,
                mapping={
                    "content": chunk.content,
                    "source": chunk.source,
                    "page": str(chunk.chunk_index),
                    "content_vector": vector_bytes,
                },
            )
        pipe.execute()

    def delete_by_source(self, source: str) -> int:
        deleted = 0
        keys = self.redis.keys(f"{self.doc_prefix}*")
        for key in keys:
            value = self.redis.hget(key, "source")
            source_value = value.decode("utf-8") if isinstance(value, bytes) else value
            if source_value == source:
                self.redis.delete(key)
                deleted += 1
        return deleted

    def search_similar(self, query: str, top_k: int = 3) -> list[StoredDocument]:
        if self.size() == 0:
            return []

        vector = self.embeddings.embed_query(query)
        vector_bytes = struct.pack(f"<{len(vector)}f", *vector)
        query_text = f"*=>[KNN {top_k} @content_vector $query_vec AS score]"

        result = self.redis.execute_command(
            "FT.SEARCH",
            self.index_name,
            query_text,
            "PARAMS",
            "2",
            "query_vec",
            vector_bytes,
            "SORTBY",
            "score",
            "RETURN",
            "3",
            "content",
            "source",
            "page",
            "DIALECT",
            "2",
        )

        return self._parse_search_results(result)

    def clear(self) -> None:
        try:
            self.redis.execute_command("FT.DROPINDEX", self.index_name)
        except Exception:
            pass
        keys = self.redis.keys(f"{self.doc_prefix}*")
        if keys:
            self.redis.delete(*keys)
        self.create_index_if_not_exists()

    def size(self) -> int:
        return len(self.redis.keys(f"{self.doc_prefix}*"))

    def _parse_search_results(self, result: list) -> list[StoredDocument]:
        documents: list[StoredDocument] = []
        if not result:
            return documents

        # RESP2 返回结构: [total, key, [field, value, ...], ...]
        if isinstance(result[0], int):
            i = 1
            while i + 1 < len(result):
                doc_id = self._decode(result[i])
                fields = result[i + 1]
                documents.append(self._parse_doc_fields(doc_id, fields))
                i += 2
            return [doc for doc in documents if doc.content]

        # RESP3 兼容解析（不同 Redis 客户端可能返回该格式）。
        if isinstance(result, list):
            flat = [self._decode(item) if isinstance(item, (bytes, bytearray)) else item for item in result]
            if "results" in flat:
                idx = flat.index("results")
                items = result[idx + 1]
                if isinstance(items, list):
                    for row in items:
                        if isinstance(row, list):
                            doc_id = None
                            attrs = None
                            for j in range(0, len(row) - 1, 2):
                                key = self._decode(row[j])
                                value = row[j + 1]
                                if key == "id":
                                    doc_id = self._decode(value)
                                elif key == "extra_attributes":
                                    attrs = value
                            if doc_id and isinstance(attrs, list):
                                documents.append(self._parse_doc_fields(doc_id, attrs))
        return [doc for doc in documents if doc.content]

    def _parse_doc_fields(self, doc_id: str, fields: list) -> StoredDocument:
        content = ""
        source = None
        page = 0
        for i in range(0, len(fields) - 1, 2):
            key = self._decode(fields[i])
            value = self._decode(fields[i + 1])
            if key == "content":
                content = value
            elif key == "source":
                source = value
            elif key == "page":
                try:
                    page = int(value)
                except Exception:
                    page = 0
        return StoredDocument(id=doc_id, content=content, source=source, chunk_index=page)

    @staticmethod
    def _decode(value):
        if isinstance(value, bytes):
            return value.decode("utf-8", errors="ignore")
        return value
