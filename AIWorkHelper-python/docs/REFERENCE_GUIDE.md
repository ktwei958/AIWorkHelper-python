# AIWorkHelper-python 参考指南（速查版）

用于日常开发、联调、排障时快速查询。

## 1. 启动命令

1. 推荐启动（Windows）：`./start.cmd`
2. 手动启动：`python -m app.run`
3. 安装依赖：`pip install -e .`

默认端口：

- HTTP: `8888`
- WebSocket: `9000`

## 2. 关键目录

```text
app/
├─ main.py                  # 路由入口 + 依赖注入 + 生命周期
├─ run.py                   # 双端口进程启动器
├─ config.py                # 配置读取与 DashScope 回退
├─ database.py              # Mongo/Redis 连接与索引
├─ auth.py                  # JWT 生成与校验
├─ websocket_manager.py     # WebSocket 连接与消息分发
├─ services/                # 业务服务层
└─ ai/                      # Agent、Tools、Memory、向量检索
```

## 3. 环境变量速查

### 服务

- `SERVER_HOST`
- `SERVER_PORT`
- `WEBSOCKET_PORT`

### 数据库

- `MONGODB_URI`
- `MONGODB_DATABASE`
- `REDIS_HOST`
- `REDIS_PORT`
- `REDIS_DB`
- `REDIS_PASSWORD`

### 鉴权

- `JWT_SECRET`
- `JWT_EXPIRE`

### AI

- `DASHSCOPE_API_KEY`
- `DASHSCOPE_BASE_URL`
- `DASHSCOPE_CHAT_MODEL`
- `DASHSCOPE_CHAT_TEMPERATURE`
- `DASHSCOPE_EMBEDDING_MODEL`
- `AI_MEMORY_MAX_TOKEN_LIMIT`

### 上传与知识库

- `UPLOAD_SAVE_PATH`
- `UPLOAD_HOST`
- `VECTOR_INDEX_NAME`
- `VECTOR_DOC_PREFIX`
- `VECTOR_DIMENSION`

## 4. DashScope Key 回退顺序

当 `DASHSCOPE_API_KEY` 为空时，按下列顺序回退：

1. `SPRING_AI_DASHSCOPE_API_KEY`
2. `AIWorkHelper-python/application.yml`
3. `../AIWorkHelper-Java/src/main/resources/application.yml`

支持字段：

- `spring.ai.dashscope.api-key`
- `dashscope.api-key`

## 5. API 速查

除了登录和健康检查等少数接口，大部分都需要：

- `Authorization: Bearer <token>`

### 用户

1. `POST /v1/user/login`
2. `POST /v1/user`
3. `PUT /v1/user`
4. `DELETE /v1/user/{user_id}`
5. `GET /v1/user/list`
6. `POST /v1/user/password`
7. `GET /v1/user/{user_id}`

### 待办

1. `POST /v1/todo`
2. `PUT /v1/todo`
3. `DELETE /v1/todo/{todo_id}`
4. `POST /v1/todo/finish`
5. `POST /v1/todo/record`
6. `GET /v1/todo/list`
7. `GET /v1/todo/{todo_id}`

### 审批

1. `POST /v1/approval`
2. `PUT /v1/approval/dispose`
3. `GET /v1/approval/list`
4. `GET /v1/approval/{approval_id}`

### 部门

1. `GET /v1/dep/soa`
2. `GET /v1/dep/{dep_id}`
3. `POST /v1/dep`
4. `PUT /v1/dep`
5. `DELETE /v1/dep/{dep_id}`
6. `POST /v1/dep/user`
7. `POST /v1/dep/user/add`
8. `DELETE /v1/dep/user/remove`
9. `GET /v1/dep/user/{user_id}`

### 群组

1. `POST /v1/group/create`
2. `GET /v1/group/{group_id}/members`
3. `POST /v1/group/members/add`
4. `DELETE /v1/group/{group_id}/members/{user_id}`
5. `GET /v1/group/{group_id}/members/{user_id}/exists`
6. `GET /v1/group/{group_id}/count`

### AI 与上传

1. `POST /v1/chat`
2. `POST /v1/upload/file`
3. `POST /v1/upload/multiplefiles`（当前未实现）

### 调试与健康

1. `GET /api/debug/memory/session/{conversation_id}`
2. `GET /api/debug/memory/sessions`
3. `DELETE /api/debug/memory/session/{conversation_id}`
4. `DELETE /api/debug/memory/sessions`
5. `GET /api/knowledge/diag/status`
6. `GET /api/knowledge/diag/search`
7. `POST /api/knowledge/diag/clear`
8. `GET /actuator/health`
9. `GET /actuator/info`

### WebSocket

- 地址：`ws://127.0.0.1:9000/ws?token=<JWT>`
- 私聊：`chatType=2`
- 群聊：`chatType=1`

关键字段：

- `conversationId`
- `recvId`
- `sendId`（后端会使用 token 对应 userId 覆盖）
- `content`
- `contentType`

## 6. 数据集合速查（Mongo）

主要集合：

1. `user`
2. `todo`
3. `approval`
4. `department`
5. `department_user`
6. `group_member`
7. `chat_log`

启动时自动创建索引：

1. `user(name)` 唯一
2. `group_member(groupId, userId)` 复合唯一
3. `chat_log(conversationId)`

## 7. 排障速查

### AI 报错 `invalid_api_key`

1. 看启动日志 `DashScope配置` 的 `keySource`
2. 检查 `.env` 的 `DASHSCOPE_API_KEY`
3. 检查 Java `application.yml` 回退来源

### WebSocket 连接失败

1. URL 是否连到 `9000/ws`
2. `token` 是否有效
3. 后端日志中是否有 `token无效或缺失`

### 知识库检索为空

1. 是否先上传并执行 `updateKnowledge`
2. Redis 是否支持 RediSearch
3. `VECTOR_DIMENSION` 与 embedding 维度是否一致

### 端口占用

- 直接用 `start.cmd`，脚本会自动清理 `SERVER_PORT` / `WEBSOCKET_PORT` 占用进程。
