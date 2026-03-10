# AIWorkHelper-python

`AIWorkHelper-Java` 的 Python 重构版后端，目标是保持原有业务能力与接口路径，同时提供更易扩展的 `FastAPI + LangChain` 架构。

这份 README 重点面向 Python 初学者：先跑通、再看懂、再能改。

## 1. 你能用它做什么

- 用户管理、待办管理、审批流、部门与群组管理
- WebSocket 实时聊天（私聊/群聊）
- AI 助手对话（Agent + Tool 调用业务能力）
- PDF 知识库更新与向量检索

## 2. 文档入口

- 新手阅读路径：[`docs/READING_GUIDE.md`](docs/READING_GUIDE.md)
- 开发速查手册：[`docs/REFERENCE_GUIDE.md`](docs/REFERENCE_GUIDE.md)
- 3 天学习计划：[`docs/LEARNING_PLAN_3_DAYS.md`](docs/LEARNING_PLAN_3_DAYS.md)

## 3. 技术栈

- Python 3.11+
- FastAPI
- MongoDB
- Redis（建议带 RediSearch 模块）
- LangChain 1.x
- DashScope（OpenAI 兼容模式）
- JWT
- WebSocket

## 4. 5 分钟启动（Windows）

1. 准备依赖服务：MongoDB、Redis
2. 复制环境变量模板：

```powershell
copy .env.example .env
```

3. 安装项目依赖：

```powershell
pip install -e .
```

4. 启动服务：

```powershell
./start.cmd
```

默认地址：

- HTTP API: `http://127.0.0.1:8888`
- WebSocket: `ws://127.0.0.1:9000/ws`

## 5. 启动后快速验证

### 5.1 健康检查

- `GET /actuator/health`
- 预期：`{"status":"UP"}`

### 5.2 登录

- `POST /v1/user/login`
- 默认管理员：`root / 123456`

说明：

- 首次启动会自动初始化管理员账号
- 除登录/健康检查/部分诊断接口外，大部分接口都需要 `Authorization: Bearer <token>`

## 6. 30 分钟掌握项目（建议顺序）

1. 跑通启动与登录
2. 阅读 `app/main.py`，理解路由组织
3. 阅读 `app/services/todo_service.py`，理解业务层写法
4. 阅读 `app/services/chat_service.py` + `app/ai/agent_service.py`，理解 AI 主链路
5. 阅读 `app/websocket_manager.py`，理解实时消息分发

如果你时间更少，优先看：`main.py -> chat_service.py -> agent_service.py -> tools.py`。

## 7. 项目结构

```text
AIWorkHelper-python/
├─ app/
│  ├─ main.py                  # FastAPI 入口、路由、启动与关闭
│  ├─ run.py                   # 双端口启动（HTTP + WS）
│  ├─ config.py                # 配置读取（支持 Java YAML 回退）
│  ├─ database.py              # MongoDB/Redis 连接与索引初始化
│  ├─ auth.py                  # JWT 生成、校验、解析
│  ├─ common.py                # 统一返回结构
│  ├─ exceptions.py            # 全局异常处理
│  ├─ models.py                # 请求/响应数据模型
│  ├─ websocket_manager.py     # WebSocket 连接与消息分发
│  ├─ services/                # 业务服务层
│  └─ ai/                      # Agent / Tools / Memory / 向量检索
├─ docs/
│  ├─ READING_GUIDE.md
│  └─ REFERENCE_GUIDE.md
├─ .env.example
├─ pyproject.toml
├─ start.ps1
└─ start.cmd
```

## 8. 关键环境变量说明

### 8.1 服务端口

- `SERVER_HOST`
- `SERVER_PORT`（默认 `8888`）
- `WEBSOCKET_PORT`（默认 `9000`）

### 8.2 数据库

- `MONGODB_URI`
- `MONGODB_DATABASE`
- `REDIS_HOST`
- `REDIS_PORT`
- `REDIS_DB`
- `REDIS_PASSWORD`

### 8.3 AI 模型

- `DASHSCOPE_API_KEY`
- `DASHSCOPE_BASE_URL`
- `DASHSCOPE_CHAT_MODEL`
- `DASHSCOPE_CHAT_TEMPERATURE`
- `DASHSCOPE_EMBEDDING_MODEL`

当 `DASHSCOPE_API_KEY` 为空时，系统会按顺序回退：

1. `SPRING_AI_DASHSCOPE_API_KEY`
2. `AIWorkHelper-python/application.yml`
3. `../AIWorkHelper-Java/src/main/resources/application.yml`

## 9. 常见问题

### 9.1 AI 返回 401 / invalid_api_key

1. 看启动日志里的 `DashScope配置: keySource=...`
2. 检查 `.env` 中的 `DASHSCOPE_API_KEY`
3. 如果走 YAML 回退，检查 Java `application.yml` 中 key 是否可用

### 9.2 WebSocket 连不上

1. 前端连接地址是否为 `ws://host:WEBSOCKET_PORT/ws?token=...`
2. JWT 是否有效
3. 终端日志是否出现 token 校验失败

### 9.3 知识库检索无结果

1. 先上传 PDF
2. 触发 `updateKnowledge`
3. 确认 Redis 支持 RediSearch

## 10. 常用接口分组

- 用户：`/v1/user/**`
- 待办：`/v1/todo/**`
- 审批：`/v1/approval/**`
- 部门：`/v1/dep/**`
- 群组：`/v1/group/**`
- AI 聊天：`POST /v1/chat`
- 上传：`/v1/upload/**`
- WebSocket：`/ws`
- 知识库诊断：`/api/knowledge/diag/**`
