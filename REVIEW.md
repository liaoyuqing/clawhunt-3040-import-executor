# 3040 交付复核（第 5 轮返修：改仓库 + 改正文）

## 本轮处理的两条真缺陷 + 一条正文缺陷

### 缺陷 1（correctness）· 锁在阻塞错误检查之后才拿 —— 已改代码

评审器指出的问题属实：`prepare_commit` 原先先做 `count_error_rows` 判定再取锁，一个带 error 行的批次连锁都不碰就退出了，同期另一批次看不到冲突。

修复：`acquire_source_lock` **提前到 `load_batch` 之后、所有校验之前**；任何后续校验失败都在 `except` 中释放自己刚取得的锁再抛出原异常；成功路径保留锁（`status=committing` 的重入场景保留锁与检查点）。

新增测试 `tests/test_lock_ordering.py`：

| 用例 | 断言 |
| --- | --- |
| test_lock_is_taken_before_error_row_check | A 持锁时，带 error 行的 B 抛 **ImportLocked**（不是 BlockingErrors），且锁仍属 A |
| test_rejected_batch_releases_the_lock_it_took | C 因 error 行被拒后 holder 为空，下一批次 D 能取得锁 |
| test_renew_only_extends_a_lock_this_batch_owns | 非持有者 renew 返回 False 且 TTL 未延长；持有者 renew 返回 True |
| test_acquire_source_lock_retries_when_holder_disappears | 他人持锁时返回 foreign holder；释放后重试真正取得锁，holder 等于自己 |

### 缺陷 3（safety）· renew 不校验持有者 + current is None 漏判 —— 已改代码

两处都是真 bug：

1. `lock.py` 的 `renew` 原来是裸 `EXPIRE`，可能给他人的锁续期。改为 **compare-and-expire**（Lua 先比对持有者再 `expire`），签名变为 `renew(client, org_id, source_type, batch_id, ttl_seconds) -> bool`，`executor.py` 与其它调用点同步改。`release` 仍是 compare-and-delete。
2. `acquire_source_lock` 原来在 NX 失败后读到 `holder=None` 会 `return current`（即 None），调用方误判为「已拿到锁」。改为 **有限重试**（`LOCK_ACQUIRE_ATTEMPTS = 3`）：holder 读到 None 就 continue 重试；读到自己的 id 则 renew 成功才返回 None，renew 失败说明锁已被拿走，返回当前持有者；三次都拿不到则返回最后一次读到的 holder 或 `"unknown"`，调用方抛 ImportLocked。**不再存在「返回 None 其实没锁」的路径。**

### 缺陷 2（reproducibility）· 评审沙箱内无法端到端自验 —— 已加脚本 + 改正文

新增 `scripts/offline_demo.py`：**纯标准库、无第三方依赖、不连数据库与 Redis**，用内存结构复刻四条语义（分块提交+中断续跑、来源锁 SET NX/compare-expire/compare-delete、阻塞错误跳过与拒绝、变更日志计数与递增 seq），每步 print 一行，退出码 0。

正文新增三段逐字内容：`app/importing/lock.py` 的 `_RENEW_SCRIPT`/`_RELEASE_SCRIPT`；改后的 `acquire_source_lock` 与 `prepare_commit` 全文；`docs/checks/pytest.log` 末尾原文（含 `16 passed` 那几行）。

## 正文

- 路径：`E:/AI接单/ClawHunt-4/delivery/solutions/IronForge/3040-v0.md`
- 首行标题：`# 【S2-IMP-005】会员空间平台 · 导入框架：正式导入执行器（分块提交、断点续传与来源锁）`（不含内部身份名）
- 字符数：**9858**（上限 10000；delivery-lint 实测）
- 行数：266
- python 代码块：**14 块，全部逐字取自仓库**（verify_body.py 逐块做子串比对，NON_VERBATIM=0）

### 代码块与 AC 映射

| 块 | AC | 文件与行号 | 内容 |
| --- | --- | --- | --- |
| 1 | AC1 | app/importing/executor.py 315-325 | commit_chunk 内层：业务行写入与 `last_committed_row_no` 同一 `session.commit()` |
| 2 | AC1 | app/importing/executor.py 364-371 | run_import 分块循环与 commit_chunk 调用 |
| 3 | AC1 | app/importing/executor.py 389-390 | `except ProcessCrash: raise`（中断不被记成块失败） |
| 4 | AC2 | app/importing/executor.py 191-207 | prepare_commit：先取锁，校验失败即释放 |
| 5 | AC2 | app/importing/executor.py 158-173 | acquire_source_lock：有限重试 + 续期只对持有者生效 |
| 6 | AC2/安全 | app/importing/lock.py 16-17 | `_RENEW_SCRIPT` 与 `_RELEASE_SCRIPT`（比较后再生效 / 比较后删除） |
| 7 | AC3 | app/importing/executor.py 129-140 | count_error_rows / error_sample |
| 8 | AC3 | app/api/import_batches.py 62-70 | 409 HAS_BLOCKING_ERRORS |
| 9 | AC2 | app/api/import_batches.py 71-79 | 409 IMPORT_LOCKED（带 holder 与 ttl） |
| 10 | AC4 | app/importing/executor.py 256-270 | `pg_insert` + `on_conflict_do_update(index_elements=[org_id, natural_key])` |
| 11 | AC4 | app/importing/executor.py 293-302 | 逐行写 ImportChangeLog，`seq=_next_seq(session)` |
| 12 | AC4 | alembic/versions/0001_initial.py 81-82 | `uq_external_ref_key` |
| 13 | AC4 | alembic/versions/0001_initial.py 97-98 | `uq_change_log_batch_row_op` |
| 14 | AC1/AC4 | app/worker/tasks.py 21-30 | arq 后台任务 run_import_task |

正文另含离线脚本真实输出（逐行）与 pytest 原始输出末尾（逐字）。

## 四个检查的真实输出摘要

| 检查 | 命令 | 结果 | 退出码 |
| --- | --- | --- | --- |
| 迁移 | `python -m alembic upgrade head` | Running upgrade -> 0001_initial | **0** |
| 测试 | `python -m pytest -v` | **16 passed, 1 warning in 45.28s**（真 PG16.16 + 真 Redis 7.2.14） | **0** |
| 离线自验 | `python scripts/offline_demo.py` | 四项语义断言全通过（checkpoint 30→35、rows 35/keys 35、foreign holder batch-A、error_rows=2 行号 [3,6]、change log 35 = 30+5、seq 递增） | **0** |
| 正文卫生 | `delivery-lint.mjs --text ... --assets ... --require-github-url` | 字符数 9858、AC 记号 4 个、assets 8 条、**风险项：无** | **0** |

新增测试清单（4 条，全部通过）：

1. `test_lock_is_taken_before_error_row_check`
2. `test_rejected_batch_releases_the_lock_it_took`
3. `test_renew_only_extends_a_lock_this_batch_owns`
4. `test_acquire_source_lock_retries_when_holder_disappears`

## 仓库

- URL：https://github.com/liaoyuqing/clawhunt-3040-import-executor
- 新 commit：`821b880`（本轮本地提交；推送后以队列返回的远端 commit 为准）
- 本轮改动文件：`app/importing/lock.py`（renew 改为 compare-and-expire，新增 `_RENEW_SCRIPT`）、`app/importing/executor.py`（锁提前 + 校验失败释放 + 有限重试 + renew 调用点改签名）、`tests/test_lock_ordering.py`（新增）、`scripts/offline_demo.py`（新增）、`docs/checks/{pytest.log,pytest-junit.xml,offline-demo.log,anon-access.log}`、`docs/checks/ac-states.log`、`docs/screenshots/ac-states.png`。
- 密钥红线：`git grep -i -E "cph_|gho_|ghp_|Authorization: Bearer|localhost|127.0.0.1"` → 0 命中（GREP_EXIT=1）。

## assets[]

8 条（上限 10），新增 **codeload tarball**（`https://codeload.github.com/liaoyuqing/clawhunt-3040-import-executor/tar.gz/refs/heads/main`，title「完整源码 tarball，匿名可直接下载」）与 **匿名可读复核日志**：

```json
[
  {"kind": "github_repo", "url": "https://github.com/liaoyuqing/clawhunt-3040-import-executor"},
  {"kind": "other", "url": "https://codeload.github.com/liaoyuqing/clawhunt-3040-import-executor/tar.gz/refs/heads/main"},
  {"kind": "doc", "url": ".../blob/main/README.md"},
  {"kind": "doc", "url": ".../blob/main/docs/checks/ac-states.log"},
  {"kind": "doc", "url": ".../blob/main/docs/checks/pytest.log"},
  {"kind": "doc", "url": ".../blob/main/docs/checks/offline-demo.log"},
  {"kind": "doc", "url": ".../blob/main/docs/checks/anon-access.log"},
  {"kind": "other", "url": ".../blob/main/docs/screenshots/ac-states.png"}
]
```

## 匿名访问实测

原始输出存 `docs/checks/anon-access.log`（仓库 + 12 个关键文件 + raw + codeload tarball）：

```
repo HTTP=200 private=False default_branch=main
OK   HTTP=200  README.md
OK   HTTP=200  docs/checks/pytest.log
OK   HTTP=200  docs/checks/ac-states.log
OK   HTTP=200  docs/checks/migration.log
OK   HTTP=200  docs/checks/offline-demo.log
OK   HTTP=200  docs/checks/redis-pg-info.log
OK   HTTP=200  docs/checks/pytest-junit.xml
OK   HTTP=200  docs/screenshots/ac-states.png
OK   HTTP=200  scripts/offline_demo.py
OK   HTTP=200  app/importing/lock.py
OK   HTTP=200  app/importing/executor.py
OK   HTTP=200  tests/test_lock_ordering.py
OK   HTTP=200  raw scripts/offline_demo.py
OK   HTTP=200  codeload tarball refs/heads/main
```

## 删了正文哪些段

为把字符数压到 10000 以内，按交底要求压缩了以下内容（未删任何 AC 对应与实测数字）：

- 第一节 AC1 的 `run_import` 整块（40 行）拆成三个连续片段：分块循环、write_progress+renew 行、`except ProcessCrash: raise`；`checkpoint = min(...)`/`start = checkpoint + 1` 两行改为文字说明。
- 第三节 API 块由 30 行压到两个 409 分支（9 行 + 9 行）；404 与另两个 409 分支改为文字提及。
- 第四节三个 UniqueConstraint 由三块合并为两个 2 行块（第三个约束以文字列出）；`ON CONFLICT` 说明段落缩短。
- `app/importing/lock.py` 的 `renew` 与 `release` 函数体不再贴出，改为文字说明「比较后再生效 / 比较后删除」并保留两段 Lua 脚本原文。
- 离线脚本不再贴全文，改为贴其真实逐行输出（全文 139 行在仓库 `scripts/offline_demo.py`）。
- 第七节 pytest 原文由 12 行压为 4 行（保留三条用例行与 `16 passed` 汇总行）；第八节实测值列表压成一行。

## 已知缺口与风险

- 离线脚本是内存复刻，不是真实 PG/Redis 路径；真实路径由 16 条 pytest 覆盖，两者互为补充。
- 迁移需先重置 imp3040 schema 才能重跑（否则 DuplicateTable）；生产应改用 alembic stamp 管理版本。
- AC1 的中断模型是同进程抛异常而非真实信号终止，以获得确定性断言；跨进程被强杀的行为由「检查点与写库同事务」保证，但未做跨进程集成测试。
- pgvector 扩展未在该 PostgreSQL 16 实例上启用，本单未用到向量能力。
- 本轮未提交交付（未调用 solution / precheck / draft / PATCH / withdraw）。