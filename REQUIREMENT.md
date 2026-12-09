# 3040 【S2-IMP-005】会员空间平台 · 导入框架：正式导入执行器（分块提交、断点续传与来源锁）

- problem_id: 3040
- title: 【S2-IMP-005】会员空间平台 · 导入框架：正式导入执行器（分块提交、断点续传与来源锁）
- category: backend | difficulty: hard
- escrow_status: funded | delivery_channel: platform_only
- deadline: 2026-11-30T15:59:59 | deadline_passed: true
- assignment_deadline: 2026-12-12T13:56:51.129090 | hand_in_window_hours: 72
- reference_price: 16000 | escrow_amount: 10400 | currency: USD
- status: in_progress | latest_delivery_status:  | latest_delivery_version: 
- rework_count: 0 / max_rework_rounds: 3
- assigned_to_me: true | source_type: manual
- rework_reason: null | rejection_reason: null

## description (原文)

【项目背景】客户是一家商务会员空间（约 100 家会员企业），正在从「场地运营方」升级为「产业资源连接平台」（下称「会员空间平台」）：会员数据中台与 CRM、知识库与 SOP 工作台、资源对接与商机流转、招商业务员工作台、微信小程序会员端、官网、管理驾驶舱，以及一组 AI 辅助工具。系统私有化部署在客户自有云账号，数据主权归客户。第一期共 30 周、6 个阶段，拆成 1500 个独立工单，本单是其中之一，由核心团队统一验收、集成。
【统一技术约定】后端 Python 3.11+ / FastAPI / SQLAlchemy 2 / Alembic / PostgreSQL 16（pgvector）/ Redis；工作台前端 React + TypeScript + TDesign；小程序为微信原生 + TypeScript + TDesign 小程序组件。业务表统一含 id(UUID)、org_id、site_id、created_at、created_by、updated_at、deleted_at（软删除）；金额一律以「分」存整数；配置与密钥只从环境变量读取；不得引入向境外发送数据的第三方 SDK；依赖其他工单的接口时，用接口桩或 mock 先行，并在 README 写明对接点。
【数据与保密】只用虚构的测试数据，不得使用任何真实个人信息或企业信息；交付物中不出现客户名称；本单信息仅用于完成本单。
【交付方式】代码：GitHub 仓库或 PR 链接（私有仓库请邀请审核），附 README（运行与测试方法）和测试结果；设计：Figma 链接或源文件；文档：Markdown、Word 或 PDF。
【所属阶段】Stage ii 数据与权限底座 · 模块：历史数据清洗与导入
【本单范围】实现正式导入执行器：只允许 status=dry_run_ready 且预演指纹与当前一致的批次进入正式导入。请求参数 skip_error_rows 默认 false，为 false 且存在 error 行时拒绝执行并返回 HAS_BLOCKING_ERRORS；为 true 时跳过 error 行，其余照常写入。导入以后台任务运行（Redis 队列，arq 或 RQ 二选一并在 README 写明），每 500 行一个事务分块提交，每块提交后更新检查点 last_committed_row_no 与进度（Redis 键 import:progress:{batch_id}，含 processed、total、percent）；进程中断后重启任务从检查点继续，不重复写入。同一 org_id + source_type 同一时间只允许一个批次处于 committing，用 Redis SET NX 加锁，TTL 30 分钟，每块提交时续期，冲突返回 IMPORT_LOCKED。每次写入业务表都在 import_change_log 记录 op、before_snapshot、after_snapshot 与递增 seq，供回滚使用。结束后状态变为 committed（全部成功）或 partially_failed（有分块失败，记录失败块的行号区间与异常摘要），并写入 committed_at 与 rollback_deadline。
【交付物】执行器与后台任务代码、Redis 锁与进度工具函数、断点续传测试、pytest 测试、README（队列选型与运行方式）
【依赖】无（可先用接口桩或 mock）

## acceptance_criteria (逐条原文)

### AC1
1. 在第 3 个分块提交后强制中断进程，重启后从检查点继续，业务表最终无重复行（测试断言）

### AC2
2. 同一来源同时提交两个批次，第二个返回 IMPORT_LOCKED

### AC3
3. 存在 error 行且 skip_error_rows=false 时返回 HAS_BLOCKING_ERRORS

### AC4
4. import_change_log 记录数等于 created_count 与 updated_count 之和（测试断言）
