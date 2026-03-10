# AIWorkHelper-python 3天学习计划（新手实战版）

目标：用 3 天时间，从“能启动”到“能改功能”。

## Day 1：跑通系统 + 理解请求主链路

### 学习目标

1. 能独立启动服务并完成登录
2. 理解 `main.py -> service -> models` 的基本调用方式
3. 能用 Postman 或脚本调用核心接口

### 必做步骤

1. 启动服务：`./start.cmd`
2. 健康检查：`GET /actuator/health`
3. 登录获取 token：`POST /v1/user/login`
4. 使用 token 调一次用户列表和待办列表

### 练习接口（按顺序）

1. `GET /actuator/health`
2. `POST /v1/user/login`
3. `GET /v1/user/list?page=1&count=10`
4. `GET /v1/todo/list?page=1&count=10`

### 验收标准

1. 你能解释为什么多数接口都需要 `Authorization: Bearer <token>`
2. 你能指出这 4 个接口在 `app/main.py` 的定义位置
3. 你能说清楚对应业务逻辑在哪个 `service` 文件

## Day 2：吃透业务层（待办 + 审批 + 部门）

### 学习目标

1. 理解业务数据结构（todo/approval/department）
2. 能定位并修改一个小业务逻辑
3. 学会看并利用统一异常返回

### 必做步骤

1. 阅读 `app/services/todo_service.py`
2. 阅读 `app/services/approval_service.py`
3. 阅读 `app/services/department_service.py`
4. 观察 `app/exceptions.py` 的统一异常处理

### 练习接口（按顺序）

1. `POST /v1/todo`（创建待办）
2. `POST /v1/todo/record`（添加记录）
3. `POST /v1/approval`（创建审批）
4. `GET /v1/approval/list?page=1&count=10`
5. `GET /v1/dep/soa`

### 验收标准

1. 你能解释待办“主状态”和“执行人状态”的区别
2. 你能解释审批为什么需要 `approvalId + approvalIdx`
3. 你能解释部门 `parentPath` 的作用

## Day 3：AI 与 WebSocket（项目核心差异点）

### 学习目标

1. 理解 AI 对话链路（ChatService -> AgentService -> Tools）
2. 理解 WebSocket 鉴权、消息路由、群聊分发
3. 能新增一个简单 AI Tool

### 必做步骤

1. 阅读 `app/services/chat_service.py`
2. 阅读 `app/ai/agent_service.py`
3. 阅读 `app/ai/tools.py`
4. 阅读 `app/websocket_manager.py`
5. 调试一次 `/v1/chat` 与 `/ws`

### 练习接口（按顺序）

1. `POST /v1/chat`
2. `POST /v1/upload/file`
3. `GET /api/debug/memory/sessions`
4. `GET /api/knowledge/diag/status`
5. `GET /api/knowledge/diag/search?query=...`
6. `POST /api/knowledge/diag/clear`
7. `WS /ws?token=<JWT>`（发送 `chatType=1/2` 消息）

### 验收标准

1. 你能画出 `/v1/chat` 的调用链路
2. 你能解释 WebSocket 中 `sendId` 为什么以后端 token 为准
3. 你能新增一个最小 Tool（例如 `echoTool`）并让模型调用到

## 每天建议产出

1. 记录 3 个“今天看懂了什么”
2. 记录 2 个“仍不清楚的问题”
3. 提交 1 个小改动（注释、日志、小功能都可以）

## 常用测试命令（PowerShell）

### 登录

```powershell
$body = @{name='root';password='123456'} | ConvertTo-Json
$login = Invoke-RestMethod -Uri http://127.0.0.1:8888/v1/user/login -Method Post -ContentType 'application/json' -Body $body
$token = $login.data.token
$headers = @{Authorization="Bearer $token"}
```

### 待办列表

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8888/v1/todo/list?page=1&count=10" -Method Get -Headers $headers
```

### AI 对话

```powershell
$chatBody = @{prompts='帮我总结今天待办';chatType=0;relationId='manual'} | ConvertTo-Json
Invoke-RestMethod -Uri http://127.0.0.1:8888/v1/chat -Method Post -Headers $headers -ContentType 'application/json' -Body $chatBody
```
