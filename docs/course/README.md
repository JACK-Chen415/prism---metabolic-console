# 科学饮食与营养摄入管理系统

数据库系统课程设计，选题为「科学饮食系统」。前端 React/Vite，后端 FastAPI，验收数据库 MySQL 8.4。备份基线为提交 `6b642a4`。

- [需求与调研](需求与调研.md)
- [数据库与系统设计](数据库与系统设计.md)
- [数据字典](数据字典.md)
- [测试与演示](测试与演示.md)
- [MySQL 建表 SQL](../../backend/mysql_migrations/0001_schema.sql)

## 空库启动

需要 MySQL 8.4、Python 3.10+ 和 Node.js 18+。安装依赖后，核心演示使用本机服务与本地构建的样式、图标，无需调用外部模型。

在自己的 MySQL 8.4 实例中创建 `prism_course` 数据库和仅有该库权限的普通账号。数据库默认字符集为 `utf8mb4`，存储引擎为 InnoDB。可选的 `compose.course.yml` 提供只绑定本地回环地址的数据库服务。使用 Compose 时，先在当前终端设定 `PRISM_COURSE_DB_PASSWORD` 和 `PRISM_COURSE_ROOT_PASSWORD`，再运行 `docker compose -f compose.course.yml up -d`。以下启动步骤也适用于手动安装的 MySQL。

从项目根目录进入后端：

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
export DATABASE_URL='mysql+aiomysql://prism_course:<编码后的密码>@127.0.0.1:13306/prism_course?charset=utf8mb4'
export JWT_SECRET_KEY='<自设的一段随机值>'
export ARK_API_KEY=''
export ENABLE_LOCAL_VERIFICATION_CODES=false
python -m alembic -c alembic.mysql.ini upgrade head
python -m app.seed.knowledge_seed --dataset core_v1
python -m app.seed.course_accounts --phone 13900008401 --nickname 演示管理员 --admin
python -m app.seed.course_accounts --phone 13900008402 --nickname 演示同学
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

密码和 JWT 密钥在本机填写。数据库密码中有 URL 保留字符时需百分号编码。账号命令会交互式要求输入密码。Windows 下可运行 `.\.venv\Scripts\Activate.ps1`，并使用 PowerShell 的 `$env:DATABASE_URL = '…'` 形式设置环境变量。

另开终端，在项目根目录运行：

```bash
npm ci
VITE_API_URL=http://127.0.0.1:8000/api npm run dev -- --host 127.0.0.1 --port 5173
```

浏览器访问 `http://127.0.0.1:5173`，API 文档在 `http://127.0.0.1:8000/api/docs`。演示使用密码登录。普通账号在「设置 → 个人资料」填好身体参数及性别后，首页会显示能量建议量。本地内存验证码默认关闭，可在开发环境显式启用；管理员始终使用密码。外部短信投递不在验收范围。

知识库初始化重复执行不会产生重复行。它会将种子拥有的记录与种子文件对齐，正式演示建好库后无需每次启动重新导入。已有 PostgreSQL 环境使用原有 `alembic.ini` 和启动方式。课设数据应以独立空库初始化。

## 测试命令

在 **已迁移和导入种子的测试库** 上设置与启动时相同的 `DATABASE_URL`，进入后端执行：

```bash
PRISM_TEST_MYSQL=1 python -m pytest -q
```

从项目根目录执行 `npx tsc --noEmit` 和 `npm run build`。
