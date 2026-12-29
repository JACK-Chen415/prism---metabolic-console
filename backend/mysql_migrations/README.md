# MySQL 8.4 课程库迁移

在 backend 目录使用项目虚拟环境与 alembic.mysql.ini。确认 DATABASE_URL 指向预期的 MySQL 库，迁移账号具有 TRIGGER 权限。先在独立测试库验证。

## 20261229_mysql_03

从 20261208_mysql_02 升级时执行 python -m alembic -c alembic.mysql.ini upgrade head。
本次只新增 BEFORE UPDATE 触发器 trg_agent_action_status，不重写已有数据，也不改变 17 张业务表的结构。复合语句通过驱动整体执行，不按分号拆分。PostgreSQL 迁移不受影响。

agent_pending_actions 的 PENDING 可改为 CONFIRMED、REJECTED 或 EXPIRED。终态不能再改变，违规更新返回 SQLSTATE 45000（错误 1644）。状态不变时允许更新，供服务端在确认后回填 result_json。触发器仅检查 UPDATE 时的状态变化，不验证用户身份、不禁止删除或重新插入，也不负责自动过期。接口仍需校验归属、加行锁并在同一事务内完成写入。

## 验证

在完成迁移并导入 core_v1 的隔离测试库运行以下命令。集成测试会写入测试数据，请勿连接日常使用的数据库。

```sh
PRISM_TEST_MYSQL=1 python -m pytest -v tests/test_mysql_course.py tests/test_mysql_agent_and_schema.py
```

test_mysql_agent_status_trigger 直接通过 SQL 验证四种状态的 16 个有序组合。每次更新后检查状态和结果字段，再回滚到保存点检查原值。并发测试另行覆盖重复确认与确认、拒绝竞争。

仅当当前版本为 20261229_mysql_03 时，可用 python -m alembic -c alembic.mysql.ini downgrade 20261208_mysql_02 撤销本次触发器。MySQL 的 DDL 会隐式提交，降级后终态保护将仅依靠应用层。
