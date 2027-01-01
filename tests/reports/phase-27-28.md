# 阶段二十七、二十八 · 私人研究与候选审核

2027-01-01 在 699ed57 的独立工作树验证。使用锁定依赖、临时 MySQL 和 Redis、独立 Celery Worker、站内样本与受控接收端。未使用真实付费模型。数据库仍为 p241，共 42 张业务表。

## 研究与复用

| 步骤 | 输入与实测 | 复跑入口 |
| --- | --- | --- |
| 264–265 | 取消第三个目标后还原横向比较，越界提交返回 422 且不建任务。身份验证有明确别名可对比，两个含义只在当轮确认。 | test_phase27.py、test_comparison.py、research.spec.ts |
| 266–267 | 纯文档配置显示项目、环境、值、单位与有效期。只有甲有决策理由，乙缺证。证书变更、回滚与恢复按经过显示。 | test_266_270_cross_project、test_267 |
| 268–269 | 生产且连接池耗尽才能采用本组有效处置。测试环境冲突、无连接池依据及结果不明均不给做法。横向比较取消固定建议。 | test_268、test_269、test_236_comparison |
| 270–272 | 生产高峰限定后，用户声称的根因不进入事实。两项目同名文件第 2 行分别为 30s、60s，逐格原文与导出一致。换版追问返回 409。撤权后详情、事件、缓存、引用及导出均拒绝，列表隐藏。 | test_272、test_237_private、phase25.spec.ts、phase26.spec.ts |
| 273 | 丙只有登录超时时提示补连接池证据。补入运行记录后仅甲的扩容成为候选，未把乙的回滚当作可复用方案。停用甲来源再查，没有其引用、做法或事件数。 | test_273 |

## 提取与审核

- 274–277 按工单、议题、小节和明确续文处理。无法归属或缺现象的段落不能批准。选项、否决、选择、理由、会议日期及生效日期分列。计划、延期、取消、合并、实际发布分开验证。
- 278 发布三份文档，更新一份只新增一项。独立 documents 进程停止后重启，重投未完成任务并重复执行，结果不重复。停用来源后重新校验资格。每轮最多派发 32 条，未见完成标志的投递 60 秒后可重发。
- 279 两个负责人读取同一候选，先保存后，旧编号提交返回 409。成员无审核入口且接口拒绝提交。负责人补写无依据根因返回 422。审核历史以追加记录保存。
- 280 同一问题在待审、退回和批准未生效时均无正式决定，生效后才返回选择。没有依据的理由保留缺证。
- 281 需求、设计、源码、故障和处理原文可按关系逐端查看，同名函数不会自动建立关系。撤销中间资料后两条相关关系都不可见。
- 282 共享复盘换版，两条经验需复核，另一份资料保持有效。重批第一条不影响第二条。废弃后重新生效也须复核。原文接口的 current 标记随版本变化，保存的旧研究引用不变。

## 283 · 逐字段验收

项目来源未授予外发许可。使用 test_283 的固定人工预期字段集逐项比对，逐字段调用原文接口核对版本、行号与原句。首次测量包含接口回读、登记生效和提交，工单包含一次退回与修订，复核包含换版后缺证检查。下表为本机自动化耗时，无法据此推算真实团队的人工审核耗时。

| 样本 | 原文核对结果与缺失值 | 审核操作 | 首次耗时 |
| --- | --- | --- | ---: |
| minutes.md | 第 1 行会议日期，第 2 行议题，第 3 行候选及决定。无理由和生效日期 | 保持缺失 | 139 ms |
| ticket.md | 第 2 行上传超时。无根因和结果 | 退回后按第 2 行补选“分片上传”到处置字段 | 84 ms |
| report.md | 第 2 行生产高峰期、登录超时、连接池耗尽，第 3 行扩容及恢复 | 无修正 | 141 ms |
| report.md 新版 | 第 3 行变为降低并发，差异与原文一致 | 重新批准 | 68 ms |

首次三项，换版只增一项。重复执行后仍为四项，受控接收端记录 0 次，旧研究引用逐字段完全一致。审核内容通过原有项目问答和私人研究读取。普通 Markdown 导入的原有导览流程独立于提取任务，零请求结论限于本次关闭外发的项目来源样本。

## 问题与复测

复选框和下拉框中同名项目导致浏览器定位不唯一，改用控件角色。登录切换测试改为等待退出完成。通用词表曾跳过别名澄清，版本 v 前缀导致漏判冲突，延期讨论曾误分到进度。三处均保留回归用例。原文换版断言分别核对动态标志与不变正文。

## 运行范围与回退

规则面向显式中文表述和可识别日期，无法可靠推断隐含因果或任意自然语言。关联由负责人明确创建。复核按来源和版本找旧依据，无法定位新段落时保留人工提示。未开展真实团队盲评、现场部署、费用核验或独立签收。

回退前暂停发布、投递和审批，核对未完成提取任务并备份数据库及原件。旧版不理解新候选和跨项目依赖，需保留新版读取鉴权或恢复匹配的整套应用与备份。不要单独回退读取服务。

## 联合回归与复跑

第一轮 118 项 Python、11 项 Playwright 通过，覆盖普通问答、导览、项目导入、故障与知识、私人研究、消息历史、撤权、停止重试、冻结和交付摘要。第二轮调整了运行记录筛选时机，避免追问原文列表带入其他环境或成功事件。补充过期配置、仅本轮确认、解析失败后回读、替代复核、建议未执行六个用例。针对受影响路径复验 59 项 Python 和 4 项浏览器。两轮有重叠。第二轮 252 首次在登录后等待入口超时。补充登录按钮就绪检查、登录响应断言并单独复跑四项，全部通过。

运行包测试 56 项、Web 单元测试 8 项通过。两种 Web 构建、TypeScript、Prettier、Ruff 与 235 项运行摘要通过。清理检查要求临时业务表与 Redis 均为空。请在干净检出复跑摘要，个人界面修改会影响文件摘要。

在本机隔离工具与锁定依赖已就绪的检出下，先确认测试端口空闲。以下为第二轮命令。

```powershell
. ./.local/activate.ps1
pnpm --filter @knowhub/agent-runtime build
pnpm --filter @knowhub/agent-runtime test
pnpm --filter @knowhub/web test
pnpm --filter @knowhub/web build
pnpm run check
.venv/Scripts/ruff.exe check backend tests deploy
$env:KH_TEST_MYSQL_PORT='13336'
$env:KH_DOCUMENT_TEST='1'
$env:KH_ALT_WEB_TEST='1'
pnpm --filter @knowhub/web build
$env:KH_UNIFIED_CASES='tests/test_phase27.py tests/test_phase28.py tests/test_extraction.py tests/test_comparison.py tests/test_inquiry.py tests/test_phase26.py tests/test_knowledge.py::test_226_extract tests/test_knowledge.py::test_227_review tests/test_knowledge.py::test_228_visibility tests/test_knowledge.py::test_229_conflict tests/test_knowledge.py::test_230_resolution tests/test_knowledge.py::test_236_comparison tests/test_knowledge.py::test_237_private tests/test_phase25.py::test_240_replay tests/test_phase25.py::test_243_supplement tests/test_phase25.py::test_244_scope tests/test_phase25.py::test_245_cases tests/test_phase25.py::test_246_config tests/test_delivery.py'
$env:KH_WEB_TEST='279 |252 |251 |231 '
./tests/acceptance.ps1 unified
```
