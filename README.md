# ClawHunt 3040 · 正式导入执行器（分块提交、断点续传与来源锁）

会员空间平台导入框架的正式导入执行器。它把一次「预演就绪」的批次分块写入业务表，
每块一个事务、提交后落检查点，进程中断后从检查点续跑，并对同一来源加 Redis 锁，
保证同一时刻只有一个批次在 committing。所有测试数据均为虚构数据。

## 1. 技术栈与选型

Python 3.11+、FastAPI、SQLAlchemy 2.x、Alembic、PostgreSQL 16、Redis。

后台任务框架选择 arq，理由：
- arq 原生 asyncio，与 FastAPI 共用同一事件循环生态，任务入队与 worker 启动都不需要额外的进程模型；
- 依赖轻，只用一个 Redis 连接，符合本单「Redis 队列」的要求；
- 任务签名即普通 asyncio 函数，替换成本低。若后续统一使用 RQ，只需把
  app/worker/tasks.py 中的 run_import_task 换成同步函数，并在 app/worker/enqueue.py 里改用 RQ 的 enqueue，其余执行器代码不变。

## 2. 目录结构

    app/
      config.py              运行期配置（全部来自环境变量）
      db.py                  SQLAlchemy engine / session
      models.py              五个表的 ORM 定义（均在 imp3040 schema）
      importing/
        policy.py            纯标准库决策逻辑（分块、续跑起点、error 行判定），执行器与离线脚本共用
        engine.py            纯标准库编排循环（逐块提交、进度后于续租、崩溃边界、失败收尾），执行器与离线自验共用
        fingerprint.py       预演指纹（canonical JSON + sha256）
        lock.py             来源锁（SET NX + Lua 比对删除）
        progress.py         进度检查点（import:progress:{batch_id}）
        executor.py         正式导入执行器（分块提交、续传、变更日志、终态）
      api/import_batches.py POST commit 接口
      worker/tasks.py       arq 后台任务
      worker/enqueue.py     arq 入队与 worker 配置
      main.py               FastAPI 入口
    alembic/                迁移（env.py + versions/0001_initial.py）
    tests/                 pytest 测试（AC1–AC4、接口、安全反向对照）
    pyproject.toml         app 包声明（setuptools，可 pip install -e .）
    pytest.ini             测试配置（testpaths=tests，pythonpath = .）
    scripts/run_checks.py  一键迁移 + 测试 + 证据落盘
    scripts/report_env.py        中间件证据采集（PG / Redis 实测信息）
    scripts/render_ac_states.ps1 渲染 AC 状态卡 PNG（Windows GDI+，无第三方依赖）
    docs/checks/                 实测证据日志
    docs/screenshots/            截图证据

## 3. 依赖

见 requirements.txt：
- Web 与数据：fastapi、uvicorn、sqlalchemy、alembic、psycopg[binary]
- 队列与缓存：arq、redis
- 测试：pytest、pytest-asyncio、httpx（FastAPI TestClient）

## 4. 安装

标准安装（评审方按这条即可，无需任何内部工具）：

    python -m venv .venv
    .venv/Scripts/python -m pip install -r requirements.txt
    .venv/Scripts/python -m pip install -e .

`pip install -e .` 按 pyproject.toml 把 app 包装进虚拟环境，装完在仓库外也能 import app；不装也能跑测试，因为 pytest.ini 中的 pythonpath = . 已把仓库根加入导入路径；scripts/offline_demo.py 自带 sys.path.insert，零第三方依赖可直接运行。

本机开发时另可用内部共享池加速，仅省下载时间，不是运行前提，仓库不依赖它；
共享池只放依赖、不放任何源码，交付代码全部在本仓库内。

## 5. 配置

所有连接参数只通过环境变量注入，仓库、脚本、README 与日志中都不出现连接串明文。

    IMPORT_DATABASE_URL       PostgreSQL 连接串（由运行环境注入）
    IMPORT_REDIS_URL          Redis 连接串（由运行环境注入）
    IMPORT_SCHEMA             表所在 schema，默认 imp3040
    IMPORT_CHUNK_SIZE         每块行数，默认 500
    IMPORT_LOCK_TTL_SECONDS   来源锁 TTL，默认 1800（30 分钟）
    IMPORT_ROLLBACK_DAYS      终态回滚截止天数，默认 7
    IMPORT_COMMITTED_BY       写入操作人，默认 import-worker

## 6. 数据库迁移

迁移在 PostgreSQL 16 上真跑：

    alembic upgrade head

该迁移创建 imp3040 schema、五张表、import_change_log_seq 序列以及幂等所需的唯一索引；
迁移版本表 alembic_version 也落在 imp3040 schema 内（alembic/env.py 按 IMPORT_SCHEMA 配置），
因此与同库其它项目的版本表互不干扰，重置只需 DROP SCHEMA imp3040 CASCADE。

## 7. 运行

启动 API：

    uvicorn app.main:app --host <监听地址> --port <端口>

启动后台 worker（arq）：

    arq app.worker.enqueue.WorkerSettings

## 8. 接口

    POST /api/v1/import/batches/{batch_id}/commit

请求体 {"skip_error_rows": false}。准入校验顺序：批次存在（404 BATCH_NOT_FOUND）→
状态必须为 dry_run_ready（409 IMPORT_NOT_READY）→ 重算预演指纹一致（409 IMPORT_FINGERPRINT_CHANGED）→
存在 error 行且未开启跳过（409 HAS_BLOCKING_ERRORS，带 error_rows 与样例）→ 获取来源锁
（409 IMPORT_LOCKED，带持有者与剩余 TTL）。通过后置 committing 并入队，立即返回
202 {task_id, batch_id}。真正写库由后台任务完成。

## 9. 逐条测试与预期输出

运行全部测试（pytest.ini 已设 pythonpath = .，无需额外设置 PYTHONPATH）：

    .venv/Scripts/python -m pytest -v

- tests/test_ac1_checkpoint_resume.py（AC1 断点续传）：先用 IMPORT_CHUNK_SIZE=10 造 35 行 4 块，
  在第 3 块提交后强制中断进程，断言检查点为 30、业务表已写 30 行、进度为 30/35；
  重启后从检查点续跑，断言最终 committed、检查点 35、业务表 35 行且自然键无重复。
- tests/test_ac2_source_lock.py（AC2 来源锁）：同一 org_id + source_type 先提交批次 A 拿到锁，
  再提交批次 B 必须抛 IMPORT_LOCKED 且返回持有者与剩余 TTL；释放锁后 B 才能进入。
- tests/test_ac3_blocking_errors.py（AC3 阻断）：批次含 2 行 error，skip_error_rows=false 时必须返回
  HAS_BLOCKING_ERRORS（error_rows=2、样例行号正确）；skip_error_rows=true 时跳过 error 行，
  只写其余行并记录 skipped_rows。
- tests/test_ac4_change_log.py（AC4 日志计数）：预置 5 行待更新 + 7 行待新增，跑完后断言
  import_change_log 记录数等于 created_count + updated_count（12），且 seq 严格递增无重复。
- tests/test_ac4_change_log_chain.py（AC4 链式日志）：同一 row_no 先后两次不同内容必须留下两条日志，
  后一条的 before_snapshot 等于前一条的 after_snapshot；同一块原样重放不得新增日志、计数增量归零。
- tests/test_ac1_replay_is_idempotent.py（AC1 重放幂等）：把检查点回拨到已提交块之前再跑一次，断言业务表与
  import_change_log 行数均不变、created+updated 归零、seq 严格递增。
- tests/test_lock_ordering.py（AC2 顺序与租约安全）：先锁后校验、被拒批次释放自己的锁、
  非持有者续期被拒、他人释放后重试取得。
- tests/test_api_commit.py：接口的 202 / 404 / 409 各错误码路径。
- tests/test_security_negative.py：故意易感的反向对照，证明错误行与被篡改指纹确实会变红、不会静默放行。
- tests/test_engine_offline.py（离线执行器自验）：不连数据库与缓存，用内存假 store 与内存假锁驱动
  app.importing.engine.drive_import，覆盖正常跑完、第 3 块后崩溃再按检查点续跑、检查点回拨重放（增量 0）、
  第 4 块抛异常（后续块不执行、失败块被记录、锁被释放）四个场景。

预期：22 passed。
（pytest.ini 的 addopts 已含 -q，再加 -q 会到 verbosity -2 而不打印汇总行，因此只传 `python -m pytest`。）

静态检查：

    ruff check .

预期：All checks passed!（配置在 pyproject.toml 的 [tool.ruff]，只用 E4/E7/E9/F 这组缺陷类规则）。

## 10. 测试结果（真实实测）

在真实 PostgreSQL 16.16 与真实 Redis 7.2.14 上执行：22 passed，退出码 0。
另在干净目录（63 个文件，排除 .venv、.git、__pycache__、.pytest_cache）用全新虚拟环境复现：
系统解释器先跑离线脚本退出码 0，装依赖后 pip install -e . 成功，仓库外 import app 成功，
用 .venv 解释器跑全量测试 22 passed，退出码 0；完整记录见 docs/checks/clean-env.log。
完整原始输出见 docs/checks/pytest.log，机器可读结果见 docs/checks/pytest-junit.xml，
迁移原始输出见 docs/checks/migration.log，中间件实测信息见 docs/checks/redis-pg-info.log，
逐条 AC 的机器可读结论见 docs/checks/ac-states.log，AC 状态卡见 docs/screenshots/ac-states.png。

## 11. 证据目录

    docs/checks/pytest.log              pytest -v 原始输出（含命令与退出码）
    docs/checks/pytest-junit.xml        pytest junit 机器可读结果
    docs/checks/migration.log           alembic upgrade head 原始输出（含命令与退出码）
    docs/checks/redis-pg-info.log       PostgreSQL / Redis 实测信息
    docs/checks/offline-demo.log        离线执行器自验原始输出（engine.drive_import 四场景）
    docs/checks/clean-env.log           干净目录复现：离线脚本、安装、导入、全量测试
    docs/checks/ac-states.log           AC × 状态项 × 期望值 × 实测值 × 证据文件
    docs/screenshots/ac-states.png      AC 状态卡画面状态

## 12. 幂等与断点续传设计

- 每块的写库与 import_batch.last_committed_row_no 更新在同一个 PostgreSQL 事务内提交，
  因此检查点永远只可能指向已经提交的行，块内崩溃会连同检查点一起回滚。
- 每块提交后写 Redis 进度（processed/total/percent）并续期来源锁 TTL。Redis 进度是观测面，
  PostgreSQL 检查点才是续传的唯一权威。块内顺序是先续租、再开事务写库，续不上租约时本块一行不落；
  提交后的续租由 engine 的 on_renew 负责，因此续租失败不会出现「数据已落库但租约已过期」的窗口。
- 重启时任务先读检查点，从下一行继续；业务表写入用 INSERT … ON CONFLICT DO UPDATE，并借
  `RETURNING xmax = 0` 区分「真插入 / 冲突更新」，据此累加 created 或 updated，重放不会让计数虚高；
  变更日志用 (batch_id, row_no, row_digest) 唯一索引 + ON CONFLICT DO NOTHING + RETURNING id，
  row_digest 是该行 payload 规范化 JSON 的 SHA-256：同一行同一内容重放不新增日志，同一行换了内容
  则追加一条新日志，所以「每次变更一条记录」与「重放幂等」互不冲突，只有真正插进去的那次才递增
  seq 并计入统计；另建 (batch_id, row_no) 普通索引供按行排查，重复执行既不重复写行、也不撞唯一约束。
  检查点保证正常路径不重放，这一层只是崩溃重放时的兜底。
- scripts/offline_demo.py 不重写编排逻辑，直接 import app.importing.engine.drive_import（纯标准库），
  用内存假 store 与内存假锁跑四个场景，因此离线自验跑的是交付代码本身的同一段主循环；
  真实 SQLAlchemy 事务边界、真实 Redis 租约、arq 调度由 pytest 覆盖。
- 每行写入都会在 import_change_log 记录 op、before_snapshot、after_snapshot 与递增 seq。
- 终态：全部成功写 committed 并记录 committed_at、rollback_deadline；部分失败写
  partially_failed，并记录失败块的行号区间与异常摘要。

## 13. 对接点说明

本单没有跨工单的接口依赖，未引入任何桩或 mock；业务表 member_space_business 为虚构的会员空间业务表，
其字段映射集中在 app/importing/executor.py 的 _business_values。若后续接入真实业务表，
只需调整该函数与 app/models.py 中的业务表定义。仓库内不引入任何向境外发送数据的第三方 SDK。
