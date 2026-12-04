# 🌈 Prism Metabolic Console

**数据库系统课设（MySQL 8.4）** → [空库部署、需求与验收材料](docs/course/README.md)

<div align="center">

**智能健康饮食管理应用** | AI-Powered Health & Diet Management

[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-61DAFB?style=for-the-badge&logo=react&logoColor=black)](https://react.dev/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Docker](https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white)](https://www.docker.com/)

</div>

---

## ✨ 功能特性

### 🍎 饮食管理
- **AI 食物识别** - 拍照即可识别食物并分析营养成分
- **每日摄入追踪** - 记录卡路里、钠、嘌呤等关键指标
- **离线优先** - 无网络时自动本地缓存，联网后自动同步

### 🤖 AI 健康顾问
- **食鉴AI** - 基于豆包大模型的智能对话助手
- **个性化建议** - 根据用户健康档案定制饮食建议
- **冲突检测** - 自动识别食物与慢性病、过敏的冲突

### 📊 健康档案
- 支持记录高血压、糖尿病、痛风等慢性病
- 管理食物过敏史
- 动态调整每日摄入目标

---

## 🏗️ 技术架构

```
┌─────────────────────────────────────────────────────────┐
│                     Frontend (React)                     │
│  TypeScript + Vite + IndexedDB (离线缓存)                │
└─────────────────────────┬───────────────────────────────┘
                          │ REST API
┌─────────────────────────▼───────────────────────────────┐
│                  Backend (FastAPI)                       │
│  Python 3.9+ | JWT 认证 | SQLAlchemy 2.0                │
└─────────────────────────┬───────────────────────────────┘
                          │
          ┌───────────────┴───────────────┐
          ▼                               ▼
┌─────────────────┐             ┌─────────────────┐
│  PostgreSQL 16  │             │   豆包大模型    │
│   (数据存储)    │             │   (AI 服务)     │
└─────────────────┘             └─────────────────┘
```

---

## 🚀 快速开始

### 前置要求

- Node.js 18+
- Python 3.10+（推荐 3.12；macOS 自带 3.9 亦可运行，见下方说明）
- PostgreSQL 16 命令行工具（Windows / macOS / Linux 均可）
- 豆包 API Key ([火山引擎](https://console.volcengine.com/))

### 1. 克隆项目

```bash
git clone https://github.com/YOUR_USERNAME/prism---metabolic-console.git
cd prism---metabolic-console
```

### 2. 配置环境变量

环境变量模板会在首次运行 `dev:local` 时自动复制；也可以手动创建：

```bash
# macOS / Linux
cp backend/.env.example backend/.env
cp .env.example .env.local

# Windows (PowerShell / CMD)
copy backend\.env.example backend\.env
copy .env.example .env.local
```

然后编辑 `backend/.env` 填入你的豆包 API Key。

### 3. 本地一键运行（推荐）

```bash
npm install
npm run dev:local
```

`npm run dev:local` 会自动识别当前平台：Windows 走 `scripts/start-local.ps1`，macOS / Linux 走 `scripts/start-local.sh`。两种平台行为一致，都会自动完成：
- 初始化工作区内隔离 PostgreSQL 数据目录 `backend/.runtime/postgres-data`
- 在本机 `5433` 端口启动本地开发数据库
- 执行 `alembic upgrade head`
- 执行知识库 seed：`python -m app.seed.knowledge_seed --dataset core_v1`
- 后台启动 FastAPI
- 后台启动 Vite 前端

默认访问：
- 前端：`http://localhost:5173`
- 后端健康检查：`http://localhost:8000/api/health`
- API 文档：`http://localhost:8000/api/docs`

#### macOS / Linux 说明

macOS 与 Linux 使用 `scripts/start-local.sh` / `scripts/stop-local.sh`，参数与 PowerShell 版本一一对应：

```bash
./scripts/start-local.sh --help          # 查看全部参数
./scripts/start-local.sh                 # 启动全部服务
./scripts/stop-local.sh                  # 停止全部服务
./scripts/start-local.sh --skip-frontend # 只起后端 + 数据库
npm run dev:local -- --skip-seed         # 透传参数给脚本
```

PostgreSQL 命令行工具按以下顺序查找：`--postgres-bin` / `POSTGRES_BIN` → `PATH` → `backend/.runtime/pgsql*/bin` → Homebrew → Postgres.app → EnterpriseDB 安装目录。

如果本机完全没有 PostgreSQL，脚本可以下载一份免安装的独立版本到项目内（无需管理员权限、不污染系统）：

```bash
./scripts/start-local.sh --download-postgres
```

也可以使用 Homebrew 安装：

```bash
brew install postgresql@16
```

Python 版本：脚本优先选择 3.10+ 解释器；若只有 macOS 自带的 3.9 也能正常运行（项目代码已兼容 3.9）。若需指定解释器，使用 `PRISM_PYTHON=/path/to/python3.12 ./scripts/start-local.sh`。

#### Windows 说明

```powershell
powershell -File ./scripts/start-local.ps1
powershell -File ./scripts/start-local.ps1 -PostgresBin "C:\Program Files\PostgreSQL\16\bin"
powershell -File ./scripts/start-local.ps1 -DatabaseUrl "postgresql+asyncpg://..."
```

#### 通用说明

- 如果想使用现有数据库，可先设置 `DATABASE_URL`，或运行 `--database-url "postgresql+asyncpg://..."`（Windows：`-DatabaseUrl`）。
- 默认统一使用本机 `localhost:5433/prism_metabolic`。`--use-docker-db`（Windows：`-UseDockerDb`）只保留给旧 Docker 库迁移/恢复场景。
- 端口被占用时，脚本只会停止本项目自己的进程；若端口被其他程序占用会明确报错，不会误杀无关进程。

### 4. 停止本地环境

```bash
npm run dev:local:stop
```

### 5. 手动方式（保留）

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate          # macOS / Linux
# .\venv\Scripts\activate          # Windows
pip install -r requirements.txt
python -m alembic upgrade head
python -m app.seed.knowledge_seed --dataset core_v1
uvicorn app.main:app --reload --port 8000

cd ..
npm install
npm run dev
```

---

## 🔍 功能实现说明（本次更新）

### 1) 饮食 AI 估算：确定性规则（非随机）

位置：`components/views/LogView.tsx`

- 先按 `category` 给固定基线值（热量/钠/嘌呤）
- 再从 `portion` 中提取数字作为乘数（限制在 `0.5 ~ 3`）
- 最后根据备注关键词做固定增量修正（例如“咸/酱/卤”增加钠，“炸/油/煎”增加热量）

这样同样输入会得到同样结果，便于追踪与测试。

### 2) 验证码登录与重置密码

后端接口：
- `POST /api/auth/send-code`
- `POST /api/auth/login-code`
- `POST /api/auth/reset-password`

位置：
- 路由：`backend/app/api/routes/auth.py`
- Schema：`backend/app/schemas/user.py`
- 验证码服务：`backend/app/services/verification_service.py`

当前是谁在“发送验证码”？
- **开发版由后端服务自己生成并返回验证码文本**（`message` 字段），用于本地调试。
- 还**没有接入真实短信网关**（如阿里云短信、腾讯云短信、Twilio）。

生产环境建议：
- 将 `VerificationService` 替换为外部短信服务适配器
- 验证码只记录日志，不回传给前端
- 增加频控、IP 限流、设备指纹、防刷策略

---

## 📁 项目结构

```
prism---metabolic-console/
├── backend/                 # FastAPI 后端
│   ├── app/
│   │   ├── api/            # API 路由
│   │   ├── core/           # 核心配置
│   │   ├── models/         # 数据库模型
│   │   ├── schemas/        # Pydantic Schema
│   │   ├── services/       # 业务服务 (AI)
│   │   └── main.py         # 应用入口
│   ├── Dockerfile
│   └── requirements.txt
├── components/              # React 组件
├── services/                # 前端服务层
│   ├── api.ts              # API 客户端
│   └── offline.ts          # 离线缓存服务
├── scripts/                 # 本地开发脚本
│   ├── start-local.ps1     # Windows 启动脚本
│   ├── stop-local.ps1      # Windows 停止脚本
│   ├── start-local.sh      # macOS / Linux 启动脚本
│   ├── stop-local.sh       # macOS / Linux 停止脚本
│   ├── lib-local.sh        # POSIX 脚本共用函数
│   └── run-local.mjs       # npm 跨平台调度入口
├── docker-compose.yml       # Docker 编排
└── package.json
```

---

## 🔐 环境变量

### 后端 (`backend/.env`)

```env
DATABASE_URL=postgresql+asyncpg://prism:prism123@localhost:5433/prism_metabolic
JWT_SECRET_KEY=your-secret-key
ARK_API_KEY=your-volcengine-api-key
DOUBAO_MODEL=your-multimodal-endpoint-id
DOUBAO_TIMEOUT_SECONDS=60
DOUBAO_MAX_RETRIES=1
DOUBAO_CHAT_MAX_TOKENS=800
CHAT_HISTORY_LIMIT=12
```

`DOUBAO_MODEL` 是主豆包多模态模型配置，文本聊天和拍照识别共用同一个模型入口。
超时、重试、输出长度和历史上下文限制用于控制聊天响应耗时；不需要额外配置独立文本模型。

豆包延迟基准测试：

```bash
cd backend
python scripts/benchmark_doubao_latency.py --runs 3 --csv
```

结果会写入 `backend/perf_results/`，只记录耗时、字符数、模型/endpoint 标识和错误摘要，不写入 API Key 或完整 prompt。

### 前端 (`.env.local`)

```env
VITE_API_URL=http://localhost:8000/api
```

> `npm run dev:local` 会把数据库连接临时覆盖到 `localhost:5433/prism_metabolic`，
> 避免和你机器上已有的 `5432` PostgreSQL 实例冲突。

---

## 📝 API 模块

| 模块 | 端点 | 功能 |
|------|------|------|
| 认证 | `/api/auth/*` | 注册、登录、Token 刷新 |
| 饮食 | `/api/meals/*` | CRUD、摄入汇总、离线同步 |
| 对话 | `/api/chat/*` | AI 对话、食物识别 |
| 健康 | `/api/conditions/*` | 慢性病、过敏管理 |
| 消息 | `/api/messages/*` | 系统通知 |

---

## ⚠️ 免责声明

本应用仅提供健康饮食建议，**不构成医疗诊断**。如有健康问题，请咨询专业医生。

---

## 📄 许可证

MIT License
