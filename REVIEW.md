# 3040 交付复核（IronForge）

## 主会话第三次派单：正文贴真实代码

本轮**只改正文**，仓库一行未动、未重新推送。上一版正文 3677 字符、0 个 python 代码块，被预检判为 documentation-only / stub。本版重写为「代码为主 + AC 映射 + 确定性复现」。

### 一、贴了哪些真实代码块与对应 AC

正文共 **14 个 python 代码块，全部逐字取自仓库**，由脚本从仓库文件按行号切片生成，并用 verify_body.py 逐块做子串比对确认 **NON_VERBATIM=0**（每块都能在仓库 .py 源文件中逐字命中）。

| 块 | 对应 AC | 文件与行号 | 内容 |
| --- | --- | --- | --- |
| 1 | AC1 | app/importing/executor.py 第 287-297 行 | commit_chunk 内层：业务行写入与 `batch.last_committed_row_no = block.block_end` 在同一 `session.commit()` 提交（检查点与写库同事务） |
| 2 | AC1 | app/importing/executor.py 第 324-362 行 | run_import：`checkpoint = min(batch.last_committed_row_no or 0, total)`、`start = checkpoint + 1`、分块循环、每块后 write_progress + renew 锁 TTL、`crash_after_blocks` 抛 ProcessCrash、`except ProcessCrash: raise` 重抛 |
| 3 | AC1 | tests/test_ac1_checkpoint_resume.py 第 36-45 行 | AC1 确定性中断与重启断言：prepare_commit 后 crash_after_blocks=3 抛 ProcessCrash，断言 last_committed_row_no==30、status 为 committing、业务表 30 行 |
| 4 | AC1 | tests/conftest.py 第 47-51 行 | 真实 PostgreSQL 16 与 Redis 夹具：db fixture 用 settings.database_url / settings.redis_url 连真实实例 |
| 5 | AC2 | app/importing/executor.py 第 146-155 行 | acquire_source_lock：Redis SET NX 取锁、TTL 续期、他人持锁则返回持有者 |
| 6 | AC3 | app/importing/executor.py 第 127-138 行 | count_error_rows / error_sample：error 行计数与样例行号 |
| 7 | AC2/AC3 | app/importing/executor.py 第 174-179 行 | prepare_commit：`raise BlockingErrors(error_rows, error_sample(rows))` 与 `raise ImportLocked(...)` 抛出点 |
| 8 | AC2/AC3 | app/api/import_batches.py 第 50-79 行 | API 404 BATCH_NOT_FOUND 与 409 IMPORT_NOT_READY / IMPORT_FINGERPRINT_CHANGED / HAS_BLOCKING_ERRORS / IMPORT_LOCKED 分支 |
| 9 | AC4 | app/importing/executor.py 第 227-241 行 | `pg_insert` + `on_conflict_do_update(index_elements=[org_id, natural_key])` 冲突目标 |
| 10 | AC4 | app/importing/executor.py 第 265-274 行 | 逐行写 ImportChangeLog：op、before_snapshot、after_snapshot、`seq=_next_seq(session)` |
| 11 | AC4 | alembic/versions/0001_initial.py 第 81-82 行 | `uq_external_ref_key` (org_id, source_type, natural_key) |
| 12 | AC4 | alembic/versions/0001_initial.py 第 97-98 行 | `uq_change_log_batch_row_op` (batch_id, row_no, op) |
| 13 | AC4 | alembic/versions/0001_initial.py 第 118-119 行 | `uq_business_org_natural_key` (org_id, natural_key) |
| 14 | AC1/AC4 | app/worker/tasks.py 第 21-29 行 | arq 后台任务 run_import_task：建 Redis/Database、prepare_commit + run_import |

四个 AC 均有对应代码：AC1→块 1、2、3、4、14；AC2→块 5、7、8；AC3→块 6、7、8；AC4→块 9、10、11、12、13、14。

### 二、确定性复现命令序列与真实输出

正文第六节给出从干净克隆到跑通的完整命令（git clone、python -m venv、pip install -r requirements.txt、两个 IMPORT_* 环境变量、alembic upgrade head、pytest -v），并写明 AC1 的「强制中断」由 `crash_after_blocks=3` 在第 3 块提交后精确抛 ProcessCrash 实现（非真杀进程、非非确定性快照），AC2/AC3 由两个批次并发请求同一来源实现。

本轮现场重跑的真实输出（真实 PostgreSQL 16.16 + 真实 Redis 7.2.14）：

```
# command: python -m pytest -v
# exit code: 0
======================= 12 passed, 1 warning in 30.22s ========================

# command: python -m alembic upgrade head
# exit code: 0
INFO  [alembic.runtime.migration] Running upgrade  -> 0001_initial, initial schema for the formal import executor
```

注：迁移前需先重置 schema（DROP SCHEMA imp3040 CASCADE + DROP alembic_version），否则 schema 已存在会报 DuplicateTable；该前置步骤与退出码已如实记录在仓库 docs/checks/migration.log。

### 三、共享池澄清与三个唯一索引实证

正文第一节已改为：**「克隆后直接按第六节命令安装运行，不依赖任何内部私有工具」**，并说明共享池 deps-pool.mjs 只是本机加速手段、不是交付前提。仓库 requirements.txt 是标准 pip 依赖清单，主会话已实测 `python -m venv .venv && .venv/Scripts/python -m pip install -r requirements.txt` EXIT=0。

三个唯一索引已**逐字贴出**（正文第四节，块 9/10/11），并写明 ON CONFLICT DO UPDATE 的冲突目标就是 `org_id + natural_key`（不含 id），故自然键相同即为同一业务行、执行更新而非新增，不产生重复行也不覆盖其它行；`import_change_log` 的 `(batch_id, row_no, op)` 唯一索引配 ON CONFLICT DO NOTHING 是幂等双保险，同一次导入重复执行不重复写变更日志。

### 四、字符数与各命令退出码

| 项 | 值 |
| --- | --- |
| 正文路径 | E:/AI接单/ClawHunt-4/delivery/solutions/IronForge/3040-v0.md |
| 正文版本 | v0（第 4 版：代码为主） |
| 正文字符数 | **9784**（上限 10000，lint 实测） |
| 正文行数 | 267 |
| python 代码块数 | **14**（全部逐字，NON_VERBATIM=0） |
| AC 记号 | AC1 AC2 AC3 AC4（lint 实测 4 个） |
| delivery-lint 退出码 | **0**（风险项：无） |
| 正文禁词扫描 | cph_/ghp_/gho_/Bearer/Authorization/placeholder/TODO/xxx/localhost/127.0.0.1/40 位 sha/裸 IP 全部 0 命中 |
| pytest -v 退出码 | 0（12 passed, 1 warning in 30.22s） |
| alembic upgrade head 退出码 | 0（Running upgrade -> 0001_initial） |
| 仓库改动 | 无（HEAD 与 origin/main 同为 9aa354259f2d86213c4b7d8ea6adac1dedd5cdd0，工作区干净，未重推） |

### 五、AC × 实际产物 × 证据路径

| AC | 实际产物 | 证据路径 |
| --- | --- | --- |
| AC1 | run_import 读 last_committed_row_no 续跑、commit_chunk 写库与检查点同事务、每块后 write_progress 与锁 TTL 续期、ProcessCrash 重抛 | docs/checks/pytest.log、docs/checks/ac-states.log、docs/screenshots/ac-states.png |
| AC2 | acquire_source_lock SET NX + TTL 续期、第二个批次 ImportLocked、API 409 IMPORT_LOCKED 带持有者与 TTL | docs/checks/pytest.log、docs/checks/ac-states.log |
| AC3 | count_error_rows/error_sample、prepare_commit 抛 BlockingErrors、API 409 HAS_BLOCKING_ERRORS 带 error_rows 与 sample、skip=true 时跳过 error 行 | docs/checks/pytest.log、docs/checks/ac-states.log |
| AC4 | _apply_business_row 写 ImportChangeLog（op/before/after/seq）、三个唯一约束 DDL | docs/checks/pytest.log、docs/checks/ac-states.log |

### 六、assets 与仓库 URL

仓库 URL：https://github.com/liaoyuqing/clawhunt-3040-import-executor

assets.json（顶层数组 7 条 http(s) 绝对地址，主会话已修，本轮未改）：

```json
[
  {"kind": "github_repo", "url": "https://github.com/liaoyuqing/clawhunt-3040-import-executor"},
  {"kind": "doc", "url": "https://github.com/liaoyuqing/clawhunt-3040-import-executor/blob/main/README.md"},
  {"kind": "doc", "url": "https://github.com/liaoyuqing/clawhunt-3040-import-executor/blob/main/docs/checks/ac-states.log"},
  {"kind": "doc", "url": "https://github.com/liaoyuqing/clawhunt-3040-import-executor/blob/main/docs/checks/pytest.log"},
  {"kind": "doc", "url": "https://github.com/liaoyuqing/clawhunt-3040-import-executor/blob/main/docs/checks/migration.log"},
  {"kind": "doc", "url": "https://github.com/liaoyuqing/clawhunt-3040-import-executor/blob/main/docs/checks/redis-pg-info.log"},
  {"kind": "other", "url": "https://github.com/liaoyuqing/clawhunt-3040-import-executor/blob/main/docs/screenshots/ac-states.png"}
]
```

### 七、已知缺口与风险

- 正文代码块为关键片段而非整函数（run_import 贴第 324-362 行、终态段 363-401 行以文字指明），以控制字符数在 10000 上限内；完整函数在仓库可查。
- `pytest -v` 耗时随机器负载变化（本次 30.22s，推送版本日志为 34.05s），通过数与退出码恒定。
- 迁移需先重置 imp3040 schema 才能在已建过的库上重跑（否则 DuplicateTable）；生产应改用 alembic stamp 管理版本。
- AC1 的中断模型是同进程抛异常而非 kill -9，以获得确定性断言；真实进程被杀时的行为由「检查点与写库同事务」保证，但未做跨进程 kill 集成测试。
- pgvector 扩展未在该 PostgreSQL 16 实例上启用，本单未用到向量能力，不影响验收。
- 本轮未提交交付（未调用 solution / precheck / draft / PATCH / withdraw），提交由主会话复核后执行。