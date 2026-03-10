# AIWorkHelper-python 阅读指南（新手版）

这份文档的目标是：让你作为 Python 初学者，在最短时间内看懂并能改动 `AIWorkHelper-python`。

配套实战计划见：[`docs/LEARNING_PLAN_3_DAYS.md`](LEARNING_PLAN_3_DAYS.md)。

## 1. 先建立全局认识

`AIWorkHelper-python` 是 `AIWorkHelper-Java` 的 Python 后端重构版，技术栈是：

- `FastAPI`：提供 HTTP API 和 WebSocket
- `MongoDB`：业务数据（用户、待办、审批、聊天记录等）
- `Redis + RediSearch`：向量知识库检索
- `LangChain + DashScope`：AI Agent 与工具调用

你可以把它理解成 5 层：

1. 接口层：`app/main.py`
2. 业务层：`app/services/*.py`
3. AI 层：`app/ai/*.py`
4. 基础设施层：`app/config.py`、`app/database.py`、`app/auth.py`
5. 实时通信层：`app/websocket_manager.py`

## 2. 10 分钟跑通项目

1. 进入项目目录：`AIWorkHelper-python`
2. 复制配置：`copy .env.example .env`
3. 安装依赖：`pip install -e .`
4. 启动服务（Windows）：`./start.cmd`

默认地址：

- HTTP: `http://127.0.0.1:8888`
- WebSocket: `ws://127.0.0.1:9000/ws`

快速验证：

- `GET /actuator/health` 返回 `{"status":"UP"}`
- `POST /v1/user/login` 使用 `root / 123456` 登录

## 3. 推荐阅读顺序（效率最高）

### 第 1 步：看启动链路

按顺序看：

1. `start.cmd`
2. `start.ps1`
3. `app/run.py`
4. `app/main.py` 的 `startup/shutdown`

你要搞清楚：

- 为什么要双端口（HTTP 8888 + WS 9000）
- 服务启动时初始化了哪些组件（数据库、索引、AI、WebSocket）

### 第 2 步：看配置与连接

按顺序看：

1. `app/config.py`
2. `app/database.py`
3. `.env.example`

你要搞清楚：

- 配置优先级是什么（`.env`、环境变量、YAML 回退）
- Mongo/Redis 在哪里初始化
- DashScope API Key 是怎么读取的

### 第 3 步：看鉴权与统一返回

按顺序看：

1. `app/auth.py`
2. `app/common.py`
3. `app/exceptions.py`

你要搞清楚：

- `Authorization: Bearer <token>` 怎么被解析
- 为什么异常最终都返回统一结构 `code/data/msg`

### 第 4 步：看一个普通业务接口（以待办为例）

按顺序看：

1. `app/main.py` 中 `/v1/todo/list`
2. `app/services/todo_service.py`
3. `app/models.py` 里的请求/响应模型

你要搞清楚：

- 路由层做参数接收
- 业务逻辑在 service
- 模型定义在 `models.py`

### 第 5 步：看 AI 聊天主链路

按顺序看：

1. `app/main.py` -> `POST /v1/chat`
2. `app/services/chat_service.py`
3. `app/ai/agent_service.py`
4. `app/ai/tools.py`
5. `app/ai/memory.py`

你要搞清楚：

- Agent 如何读取历史上下文
- Tool 是如何被模型调用的
- 聊天历史如何压缩成摘要

### 第 6 步：看 WebSocket 聊天主链路

按顺序看：

1. `app/main.py` -> `/ws`
2. `app/websocket_manager.py`
3. `app/services/group_service.py`

你要搞清楚：

- `token` 校验流程
- 私聊与群聊分发差异
- 群成员自动补齐兼容逻辑

## 4. 两条关键时序（必须掌握）

### 4.1 AI 对话时序

1. 前端调用 `POST /v1/chat`
2. `ChatService.handle_ai_chat` 处理业务日志并调用 Agent
3. `AgentService.chat` 组装系统提示词 + 历史上下文 + 用户输入
4. Agent 按需要调用 `AITools`
5. 输出结果写入会话记忆并返回前端

### 4.2 WebSocket 群聊时序

1. 客户端连接 `/ws?token=...`
2. `WebSocketManager.connect` 校验并绑定 userId
3. 收到消息后解析 JSON -> `ChatMessage`
4. 群聊进入 `_handle_group_chat`
5. 保存聊天记录并按群成员在线分发

## 5. 新手常见改动入口

### 场景 A：新增一个 HTTP 接口

1. 在 `app/models.py` 定义请求/响应模型
2. 在 `app/services/*.py` 写业务逻辑
3. 在 `app/main.py` 挂路由
4. 补日志和异常处理

### 场景 B：新增一个 AI Tool

1. 在 `app/ai/tools.py` 的 `build()` 中新增 `@tool`
2. Tool 的 docstring 要写清楚触发语义
3. 返回文本尽量结构化、简短、可复用

### 场景 C：排查 AI 不可用

1. 看启动日志 `DashScope配置` 的 `keySource`
2. 确认 `.env` 的 `DASHSCOPE_API_KEY`
3. 再检查 Java `application.yml` 回退路径

## 6. 建议你第一天这样学

1. 跑通项目并登录成功
2. 打一个断点走通 `/v1/todo/list`
3. 调一次 `/v1/chat`，观察 Agent 日志
4. 用 WebSocket 发一条群聊消息
5. 修改一个小需求（如新增一个查询 Tool）

做到上面 5 步，就已经具备继续维护这个项目的能力。
