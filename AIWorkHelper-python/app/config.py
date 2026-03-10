from functools import lru_cache
import logging
import os
import re
from pathlib import Path

from pydantic import PrivateAttr
from pydantic_settings import BaseSettings, SettingsConfigDict

LOGGER = logging.getLogger("aiworkhelper.config")


def _mask_secret(secret: str) -> str:
    value = (secret or "").strip()
    if not value:
        return "(empty)"
    if len(value) <= 10:
        return "***"
    return f"{value[:6]}...{value[-4:]}"


def _read_text_best_effort(path: Path) -> str:
    for encoding in ("utf-8", "utf-8-sig", "gbk"):
        try:
            return path.read_text(encoding=encoding)
        except Exception:
            continue
    return path.read_text(encoding="utf-8", errors="ignore")


def _clean_yaml_value(raw_value: str) -> str:
    value = raw_value.strip()
    if " #" in value:
        value = value.split(" #", 1)[0].rstrip()
    if value.startswith(("'", '"')) and value.endswith(("'", '"')) and len(value) >= 2:
        value = value[1:-1]
    return value.strip()


def _flatten_yaml(path: Path) -> dict[str, str]:
    text = _read_text_best_effort(path)
    values: dict[str, str] = {}
    stack: list[tuple[int, str]] = []

    for raw_line in text.splitlines():
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue

        match = re.match(r"^(\s*)([A-Za-z0-9_-]+):(.*)$", raw_line)
        if not match:
            continue

        indent = len(match.group(1).replace("\t", "    "))
        key = match.group(2)
        suffix = match.group(3).strip()

        # 通过缩进栈还原 YAML 层级路径，例如 spring.ai.dashscope.api-key。
        while stack and indent <= stack[-1][0]:
            stack.pop()

        if not suffix:
            stack.append((indent, key))
            continue

        value = _clean_yaml_value(suffix)
        if not value:
            continue

        full_path = ".".join([node_key for _, node_key in stack] + [key])
        values[full_path] = value

    return values


def _first_non_empty(*values: str | None) -> str | None:
    for value in values:
        if value and value.strip():
            return value.strip()
    return None


def _parse_float(value: str | None, default: float) -> float:
    if value is None:
        return default
    try:
        return float(value)
    except Exception:
        return default


def _resolve_yaml_candidates() -> list[Path]:
    python_root = Path(__file__).resolve().parents[1]
    repo_root = python_root.parent
    cwd = Path.cwd()

    candidates = [
        python_root / "application.yml",
        cwd / "application.yml",
        repo_root / "AIWorkHelper-Java" / "src" / "main" / "resources" / "application.yml",
    ]

    result: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        try:
            key = str(candidate.resolve())
        except Exception:
            key = str(candidate)
        if key in seen:
            continue
        seen.add(key)
        if candidate.exists():
            result.append(candidate)
    return result


def _apply_dashscope_fallbacks(settings: "Settings") -> "Settings":
    key_source = "env:DASHSCOPE_API_KEY/.env"
    selected_yaml_path: Path | None = None
    selected_yaml_values: dict[str, str] = {}

    if settings.dashscope_api_key and settings.dashscope_api_key.strip():
        settings.dashscope_api_key = settings.dashscope_api_key.strip()
    else:
        # 当 DASHSCOPE_API_KEY 为空时，按与 Java 项目兼容的顺序回退读取。
        spring_env_key = (os.getenv("SPRING_AI_DASHSCOPE_API_KEY") or "").strip()
        if spring_env_key:
            settings.dashscope_api_key = spring_env_key
            key_source = "env:SPRING_AI_DASHSCOPE_API_KEY"
        else:
            for yaml_path in _resolve_yaml_candidates():
                yaml_values = _flatten_yaml(yaml_path)
                fallback_key = _first_non_empty(
                    yaml_values.get("spring.ai.dashscope.api-key"),
                    yaml_values.get("dashscope.api-key"),
                )
                if not fallback_key:
                    continue

                settings.dashscope_api_key = fallback_key
                key_source = f"yaml:{yaml_path}"
                selected_yaml_path = yaml_path
                selected_yaml_values = yaml_values
                break

    if selected_yaml_values:
        base_url = _first_non_empty(
            selected_yaml_values.get("spring.ai.dashscope.base-url"),
            selected_yaml_values.get("dashscope.base-url"),
        )
        chat_model = _first_non_empty(
            selected_yaml_values.get("spring.ai.dashscope.chat.options.model"),
            selected_yaml_values.get("dashscope.chat.model"),
        )
        chat_temperature = _first_non_empty(
            selected_yaml_values.get("spring.ai.dashscope.chat.options.temperature"),
            selected_yaml_values.get("dashscope.chat.temperature"),
        )
        embedding_model = _first_non_empty(
            selected_yaml_values.get("spring.ai.dashscope.embedding.options.model"),
            selected_yaml_values.get("dashscope.embedding.model"),
        )

        if base_url:
            settings.dashscope_base_url = base_url
        if chat_model:
            settings.dashscope_chat_model = chat_model
        if embedding_model:
            settings.dashscope_embedding_model = embedding_model
        if chat_temperature:
            settings.dashscope_chat_temperature = _parse_float(chat_temperature, settings.dashscope_chat_temperature)

    settings._dashscope_api_key_source = key_source
    settings._dashscope_source_file = str(selected_yaml_path) if selected_yaml_path else ""

    if settings.dashscope_api_key:
        LOGGER.info(
            "DashScope config loaded: keySource=%s, key=%s, baseUrl=%s, chatModel=%s, embeddingModel=%s",
            settings._dashscope_api_key_source,
            _mask_secret(settings.dashscope_api_key),
            settings.dashscope_base_url,
            settings.dashscope_chat_model,
            settings.dashscope_embedding_model,
        )
    else:
        LOGGER.warning(
            "DashScope API key is missing. Set DASHSCOPE_API_KEY or SPRING_AI_DASHSCOPE_API_KEY, "
            "or configure spring.ai.dashscope.api-key / dashscope.api-key in application.yml."
        )

    return settings


class Settings(BaseSettings):
    # 从 .env 读取配置，未识别字段忽略，便于与 Java 工程共存配置项。
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "aiworkhelper"

    server_host: str = "0.0.0.0"
    server_port: int = 8888
    websocket_port: int = 9000

    mongodb_uri: str = "mongodb://127.0.0.1:27017"
    mongodb_database: str = "aiworkhelper"

    redis_host: str = "127.0.0.1"
    redis_port: int = 6379
    redis_db: int = 0
    redis_password: str | None = None

    jwt_secret: str = "kuangbiao.camps.aiworkhelper.jwt.secret.key.2024.secure.minimum.256bits"
    jwt_expire: int = 8640000

    dashscope_api_key: str = ""
    dashscope_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    dashscope_chat_model: str = "qwen-max"
    dashscope_chat_temperature: float = 0.7
    dashscope_embedding_model: str = "text-embedding-v3"

    ai_memory_max_token_limit: int = 2000

    upload_save_path: str = "upload/"
    upload_host: str = "http://127.0.0.1:8888"

    vector_index_name: str = "knowledge_java"
    vector_doc_prefix: str = "doc:knowledge_java:"
    vector_dimension: int = 1024

    _dashscope_api_key_source: str = PrivateAttr(default="env:DASHSCOPE_API_KEY/.env")
    _dashscope_source_file: str = PrivateAttr(default="")


@lru_cache
def get_settings() -> Settings:
    # 配置全局缓存，避免重复解析环境变量与 YAML。
    return _apply_dashscope_fallbacks(Settings())
