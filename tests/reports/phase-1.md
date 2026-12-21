# KnowHub 阶段一测试报告

**截至 2026-12-19，步骤 01～10 已通过各步验证。阶段一待用户验收，阶段二未开始。**

| 核对项 | 实际结果 |
| --- | --- |
| 步骤 01 | 用户已确认需求核对表通过 |
| Windows 本地回归 | Python 离线 35 项通过，2 项集成按设计跳过。Node 32 项通过。Ruff、TypeScript、Prettier 通过 |
| Web | Jest 1 项通过，Next.js 生产构建成功，Playwright Chromium 1 项通过 |
| 真实容器 | MySQL 8.4.13 和 Redis 7.4.12 重启前后各 3 项通过，独立持久化探针通过 |
| 锁文件 | 最终依赖的两次独立安装结果一致，格式与类型反例均正确拒绝 |
| 真实模型 | deepseek-flash 复测通过。只读工具 1 次，中止后正文增量 0 条，认证反例返回 401 |

## 本机复测入口

在 PowerShell 进入 `D:\KnowHub`，执行 `. .\.local\activate.ps1` 载入本机工具路径。该脚本依赖本次 Codex 工作目录中的工具，换机请按仓库 README.md 安装。Docker 测试使用的临时虚拟机已关闭，复跑数据测试需要本机 Docker 环境。

| 检查 | 从仓库根目录运行 |
| --- | --- |
| 离线 Python | `uv run --locked pytest -q` |
| pi 与协议 | `pnpm --filter @knowhub/agent-runtime build` 后执行 `pnpm --filter @knowhub/agent-runtime test` |
| 网页 | 依次执行 `pnpm --filter @knowhub/web test`、`pnpm --filter @knowhub/web build`、`pnpm --filter @knowhub/web smoke` |
| 核对类型与格式 | `pnpm run check`、`uv run --locked ruff check backend tests`、`uv run --locked ruff format --check backend tests` |
| 第 10 步离线 | `node --test agent-runtime/test/model.test.mjs` |

## 2026-12-19 · 步骤 02 · 可重复使用的验收样本

**通过**。pytest tests/test_fixtures.py 共 3 项通过。将 D:/1218Test 的 8 份 Markdown 原样复制到 tests/fixtures/pilot，原件和副本的 SHA-256 一致，逐一匹配 GitHub 的 fastapi/full-stack-fastapi-template 提交 a79cf1cd4c4b3884b24a9361844726736ae423fb 的 Git blob。检查两个虚构项目的独有事实、版本、冲突、诱导文本及角色。12 道中文题的出处覆盖全部 8 份资料，行号和定位词核对通过。题集仍为草稿，待用户审核，未用于评分。

## 2026-12-19 · 步骤 03 · 仓库目录与配置说明

**通过**。pytest tests 共 5 项通过。新增 tests/test_layout.py 的目录与示例配置检查均通过。创建前后比对已有文件哈希及 D 盘根目录、memory-bank 文件列表，未覆盖原件，未在仓库外新增应用源码。

## 2026-12-19 · 步骤 04 · 依赖与代码检查

**通过**。Python 3.13.18、uv 0.14.0、Node 24.24.0、pnpm 9.15.2。在 tests/check-locks.ps1 中两次独立锁定安装，比较虚拟环境包列表与 pnpm 依赖树，结果一致。Ruff 发现故意引入的格式错误，tsc 报 TS2322。移除探针后检查通过。修复目录测试的 SIM905 后，pytest 5 项、Ruff 与 pnpm run check 通过。

## 2026-12-19 · 步骤 05 · 最小网页入口

**通过**。新增 React 19、Next.js 16、Tailwind CSS 与 Radix 图标入口。pnpm --filter @knowhub/web test 的 Jest 组件测试、build 生产构建、smoke 的 Playwright 生产首页访问及 pnpm run check 均通过。首页返回 HTTP 200，标题和状态可读，无页面异常。系统 Edge 启动失败，改用 Playwright 配套 Chromium 和动态端口复验通过。状态为占位，未请求后端。

## 2026-12-19 · 步骤 06 · FastAPI 存活与错误响应

**通过**。pytest 共 10 项通过，含 HTTPX 直接调用 ASGI 的 5 项用例，覆盖存活、404、403、422 和未处理异常。Ruff 检查通过。首次 Uvicorn 探测启动期超时，等待服务就绪后真实回环请求分别返回 200 和 404。

## 2026-12-19 · 步骤 07 · pi 执行进程最小入口

**通过**。pi-agent-core 和 pi-ai 均锁定 1.10.0。修正对旧顶层 stream 导出的假设后，build、test 和 pnpm run check 均通过。Node 子进程只接收 SystemRoot 与 PORT，实际加载两个 ESM 模块，GET 存活成功，工具路径与 POST 返回 404。未连接数据库、挂载原文或调用模型。前端测试依赖 jest-dom 固定到 6.9.1 后，Jest 和 Playwright 回归通过。

## 2026-12-19 · 步骤 08 · 真实 MySQL 与 Redis

**通过**。本机未装 Docker Desktop 或 WSL，用临时 QEMU/Alpine 虚拟机运行 Docker 29.10.2 和仓库 deploy/test.yaml，Windows Python 客户端与虚拟机同一命令会话运行，解决跨会话连接超时。MySQL 8.4.13、Redis 7.4.12。pytest tests/test_data.py 在重启前后各 3 项通过（7.19 秒、6.07 秒）。两组验证事务回滚、提交、独立测试表、Redis 写入及到期，拒绝生产环境名。restart_probe.py 在重启后以新连接读回已提交的 42 和两个逻辑库同名键的不同值，并清理探针。虚拟机已关闭。Docker Desktop 专用的 PowerShell 入口仅检查语法，未在 Docker Desktop 上运行。

## 2026-12-19 · 步骤 09 · 跨语言消息校验

**通过**。协议 v1 在 Python 和 Node 两端接受相同的 8 条合法消息，拒绝 14 条非法消息，并验证 65536 字节上限、越界、非法 UTF-8 和 JSON。Python 协议 24 项通过，Node 含存活共 24 项通过。构建和 pnpm run check 通过。Python 全套离线运行 35 项通过，2 项数据集成按设计跳过，真实数据库验证见步骤 08。

### 步骤 04 最终依赖复核

pnpm list 输出的依赖属性顺序在两次安装间变化。tests/installed.py 改为按实际安装路径、包名和版本排序。包含步骤 05～10 依赖的两次独立安装经 tests/check-locks.ps1 复验一致。Python 包列表一致，Ruff 与 TypeScript 临时错误均被检出，移除后恢复通过。

## 2026-12-19 · 步骤 10 · pi 与 DeepSeek 兼容性

**真实联调复测通过，阶段一待用户验收。** 在 Windows 本机运行 Node 24.24.0 与 pi 1.10.0，模型为 DeepSeek 官方 deepseek-flash。仅发送固定的合成提示、只读工具定义和示例代号。没有发送试点文件，也没有新增生产接口。

| 验证 | 观测结果 | 结论 |
| --- | --- | --- |
| 首次联调 | 2 次请求，11 次工具执行，未收到目标文本，触发 request_guard | 未通过，保留首轮记录 |
| 限制工具后复测 | 2 次请求，工具成功 1 次，文本增量 1 条，第二次请求收到中止信号，之后新增正文 0 条 | 通过 |
| 错误密钥 | 单独使用明确无效的占位值，官方接口返回 HTTP 401，分类 auth，未执行工具、未输出正文 | 通过 |
| 凭据检查 | 比对真实探测输出、费用记录、测试代码与报告，未发现密钥明文。受控错误测试也检查错误消息不回显凭据 | 通过 |
| 本地回归 | 8 项模型与预算用例通过，包含在 Node 共 32 项中。pnpm run check 通过 | 通过 |

复测输出保留如下。

```json
{"outcome":"aborted","tools":1,"deltas":1,"late":0,"requests":2,"transportAborted":true}
```

首轮提示要求重复结果，模型重复请求工具。现由测试入口明确指定第一轮的只读函数，第二轮设置 tool_choice 为 none。即使服务端仍返回工具调用，pi 的 beforeToolCall 也会阻止重复执行。测试只接受第二次请求在收到首段正文之后触发的中止信号。此结果验证了客户端传输中止和事件行为，不能据此推断服务商内部的计费终止时刻。

### 预算核对

按 [DeepSeek 官方价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/) 的高峰未命中费率保守计算。本地账本为 D:/KnowHub/.local/deepseek-costs.json，金额以百万分之一元存储。以下金额均为人民币元。

| 请求 | 输入 / 输出 token | 已知用量的费用上界 | 未结预留 |
| --- | --- | ---: | ---: |
| 首轮 1 | 307 / 41 | 0.000942 | 0 |
| 首轮 2 | 364 / 329 | 0.003360 | 0 |
| 复测 1 | 320 / 36 | 0.000928 | 0 |
| 复测 2 | 主动中止，无完整用量 | — | 2.101248 |
| 无效占位凭据 | 401，无用量回执 | — | 2.101248 |
| 合计 | | 0.005230 | 4.202496 |

30 元上限下，可再预留 25.792274 元。无效占位请求未使用用户密钥，账本仍按缺少完整用量的规则保留该笔预留。两轮探测前后的[账户余额查询](https://api-docs.deepseek.com/zh-cn/api/get-user-balance/)在返回精度下分别相差 0.00 元。余额差与预留均不能确定最终费用，实际扣费以官方账单为准。不要删除账本或把全部预留记为支出。

### 用户验收建议

1. 先通过上方复测命令运行离线检查，核对协议、工具限制和预算测试。离线模型测试不调用官方接口。
2. 核对本节真实联调结果与费用记录。如需重新调用，确认进程已加载 DEEPSEEK_API_KEY，在仓库根目录运行 `node agent-runtime/test/probe/live.mjs`。此操作会占用预算。
3. 核对试点题集草稿。题集须另经用户审核才能冻结，当前未进行问答质量评分。

阶段二从步骤 11 开始，等待用户确认阶段一验收通过。
