# KnowHub

## 阶段二十四至二十五 · 项目知识与私人研究

升级前备份数据库和私有文件卷。执行 `alembic upgrade head` 到 p241，重建 Web 与 pi，重启 API、answers 和 documents Worker。API 需要与 Worker 使用同一 Redis 队列。保留旧资料时，项目负责人可重复调用 `POST /api/projects/{pid}/knowledge/backfill`。无法确定的类型显示为待分类。降级保护会阻止直接丢弃已有知识记录。

### 在项目中核对依据

在项目页展开“项目知识与依据”。先选择资料版本，核对来源、版本号和原行，再登记类型、业务状态与生效日期。d 表示手工文档版本，f 表示已发布的来源文件版本。上传时间与业务日期分别保存。负责人可以确认替代、关联文档与代码、登记适用事实、审核经验或给出冲突结论。成员可读原文和提交候选经验。

- 填写模块名或配置项，再问“当前方案”“历史方案”或“如何实现，为什么选型，何时上线”。这条站内查询走 `/knowledge/ask`，原有会话、普通搜索和导览继续使用各自的项目修订。
- 决策依据每项单独一行，使用“问题、候选、决定、原因、日期”作为字段名，以中文冒号分隔字段和值。日期可省略，有值时用 YYYY-MM-DD。登记为已确认并设为生效后才参与选型回答。进度记录须登记为研发记录并生效，同一行需有模块、日期与状态。
- 故障记录首行为“类型：故障复盘”或“类型：已解决工单”。后续逐行标注现象、原因、处理、条件。缺少现象时不生成候选。多份依据可向 `POST /api/projects/{pid}/knowledge/experiences` 提交 `{"refs":[{"key":"d1","first":1,"last":3},{"key":"f2","first":2,"last":3}]}`。编号以该项目实际目录为准。原依据更新后用新版本重新提取并审核。
- 可比事实采用“环境 对象=值”的原文格式，如 `production login.timeout=30s`。先按原行登记事实，再以完整对象名核对分歧。原文中未明确记载的内容不会从文件名、依赖或上传日期推断。

### 事件审核与核对

经验按事件审核。新提取的原文可带“原始工单号”或“工单号”，其次可带“小节标识”或“小节ID”。缺少这些字段时，同版本的相同行段集合只提交一次。需给已有事件补充材料时，负责人选定新原文行段，在“行段操作”中按事件编号选择“补充依据”，核对新旧行段并批准。退回不会覆盖上次批准结果。存量事件归属有歧义时，核实后通过“修改表述”重新送审。

在“项目知识与依据”输入模块并问“登录超时有什么经验”，可加“只查连接池耗尽”。“当前方案”“现行方案”“现在用什么方案”需要生效正文支持。私人研究可问“比较生产 login.timeout 配置”，例如生效文档写有 `production login.timeout=30s`。结果只说明文档记载。源码限流核对仅确认同一函数内可解析的请求频率判断和直接 429 响应，复杂封装仍需回读。

### 私人研究

在“我的项目”打开“私人研究”，选择 2 至 10 个项目，输入模块名或问题。每个项目单独查找候选，引用号在项目内编号。经验只使用已批准且仍可读的版本。退出后清空所选范围。历史入口列出最近 20 次申请中本人仍能读取的已完成结果，失去依赖权限后合并结果整体隐藏。已导出的本地文件无法远程收回。

默认站内处理。勾选模型辅助后，只在参与外发的每条原文和路径获准时，允许 pi 从各项目的候选片段中选择相关引用。含手工文档的候选留在站内。审核经验与历史消息不作为模型输入。模型返回的下标必须落在对应项目内，修复请求也重新核权，预算沿用现有账本。

[阶段二十四验收记录、限制与复验命令](tests/reports/phase-24.md)

## 阶段二十三 · 多语言源码

项目目录、ZIP、远端镜像按[同一规则](contracts/project-files.json)识别文件。项目说明、清单、部署文件名优先。手工上传继续只接受 Markdown。默认支持 Java、Python、JavaScript、TypeScript 和 TSX 的结构化定位。Java 支持类型、普通方法和构造器，尚不解析调用链。Go、C、C++、C#、Rust、PHP、Vue、HTML、CSS、SCSS、Kotlin 及脚本、Swift、Dart、Ruby、SQL、Shell、PowerShell 提供全文检索和原始行引用。文本命中可能来自字符串或注释。

在已发布目录选择“在此文件查找”，按当前文件实际能力使用精确定位或关系查询。文本片段不超过 60 行或 16 KiB。空文件和超限单行不提供正文引用。单文件 2 MiB，每次最多 1,000 件、合计 32 MiB。源码默认不外发，仅授权路径时也保留整轮站内查询。

**升级与恢复**　部署时先同步锁定的 Python 依赖、构建 pi 和 Web。API 与 documents Worker 使用相同配置。需要先保留 Java 文本基线时，两者启动前均设置 `KH_JAVA_INDEX=text`，导入发布并记录快照编号。恢复默认配置后重启两者，重新导入相同目录，核对候选中的定义与局部诊断后发布。解析失败不会自动切换模式。负责人可携带会话和 CSRF 令牌向 `POST /api/projects/{pid}/sources/{sid}/stages/restore-text` 提交 `{"current":"当前快照编号","target":"原文本快照编号"}`。仅可恢复同来源、同版本集合和相同远端记录的已发布文本索引，返回新修订。未保留文本基线时需显式切换模式、重新导入和发布。

[阶段二十三报告与复验方式](tests/reports/phase-23.md)

截至阶段二十三迁移为 p160。见[阶段十九实测](tests/reports/phase-19.md)、[阶段十八实测](tests/reports/phase-18.md)、[阶段十六与十七实测](tests/reports/phase-16-17.md)、[阶段十五实测](tests/reports/phase-15.md)、[阶段十四实测](tests/reports/phase-14.md)、[阶段十三实测](tests/reports/phase-13.md)、[阶段十二实测](tests/reports/phase-12.md)、[阶段十一实测](tests/reports/phase-11.md)、[部署与回退](deploy/release.md)和[备份与恢复](deploy/recovery.md)。首版 p67 的[交付记录](tests/reports/phase-9.md)及下文各阶段笔记保留当时的环境信息。

## 阶段二十二 · 源码证据

重新导入并发布后可查 Python、Node 的依赖声明和 Compose 的公开服务行。可提问“前后端声明了哪些框架？”或“如何扩展文档格式？”。技术栈回答分别列出声明、导入和明确环境的运行记录。配置中的命令、环境变量和混合行不会生成 Compose 检索片段。

默认首次每项最多读取 12 行，后续工具按缺口补读。候选 60/24 策略只用于隔离比较。见[逐题结果和复验方式](tests/reports/phase-22.md)。

## 阶段二十、二十一 · 静态关系与源码自测

发布源码后在项目源码页选择符号引用、模块依赖、调用路径、API 路由、数据库模型或待核实调用，按名称或路径筛选，点击行号打开原文。旧快照需重新导入发布才能生成关系。提问“修改 go 会影响哪些模块？”可查看有据可查的直接使用、间接依赖和动态线索。结果限同一可见来源，不保证运行时覆盖。查询工具只返回位置，证据需另行读取。

见[静态关系记录](tests/reports/phase-20.md)、[源码自测与交付范围](tests/reports/phase-21.md)和[十题候选集](tests/reports/self-review.md)。真实模型质量、Linux 现场与新人独立验收仍待核对。

## 阶段十九 · 研发记录与项目时间线

在“连接仓库”填写 UTC 起止日期，两端均包含。留空时只同步文件。保存后立即同步并检查预览中的记录总数、排除数和文件变化。修改日期、分支或目录后需再次确认。限定目录时只纳入该目录的提交。整仓模式还同步按更新时间筛选的问题，以及目标为指定分支的请求。已合并请求按合并时间筛选，其余按更新时间筛选。

在项目中打开“项目时间线”，可核对提交、问题创建和状态变化、已合并请求及有明确日期的文档记录。未给出日期的变更单列。问“项目进展和时间线”可获得站内整理的段落及原文引用。每条研发引用保留回答当时的快照，平台链接可能显示后来的内容。提交、关闭或合并均不足以证明已上线。

研发记录默认禁止外发。只有当前可见来源需要的类别都已获准时，pi 才能调用只读研发查询。导入前确认负责人和成员对仓库级问题与请求的可见范围，GitLab 保密问题不纳入。

## 阶段十八 · GitHub 与 GitLab 只读同步

管理员按[部署指南](deploy/release.md)允许平台。负责人在“源码来源”选择 GitHub 或 GitLab，登记后打开“连接仓库”。填组织和仓库路径、可选分支与目录。仅提供限定到目标仓库的只读令牌，公开仓库可匿名。保存时留空会切换为匿名，重新保存会重置定时。

选择“立即同步”，稍后“刷新状态”。首轮和分支、目录范围变化需要逐项核对预览并确认镜像策略。后续同范围完整同步会移除已消失或被过滤的文件。暂停保留授权范围内的读取，断开清除凭据并停止该来源的读取与同步。项目成员先取得来源授权，再用“我的仓库权限”核验自己的读取资格。远端无法确认时暂时隐藏内容。单独的模型外发授权仍默认关闭。

## 阶段十六与十七 · 源码问答与新人导览

登录后打开已获授权的项目。导览按当前用户可见的来源生成，展示结构、技术栈和有行号的阅读路线。申请时按项目、资料修订、授权范围、策略版本、提示词与模型配置去重。源码导览使用本地静态提取，启动声明不能证明服务已运行。

问答可以浏览目录、查找定义、搜索和补读。用户选定同名函数的模块后，追问按最新快照重新定位。外发默认关闭。任一可见来源缺少路径或对应内容类别的外发授权时，问答转到站内检索，授权成员仍能回看原文。问答入口仍要求启用模型配置，独立的站内搜索不依赖模型。

在项目根目录执行 `pwsh -NoProfile -File tests/acceptance.ps1 -Step sourceqa` 复核隔离样本。先按[验收指南](deploy/acceptance.md)更新运行时及测试 Web 构建。以下保留早期阶段的交接记录。

## 阶段十五 · 发布与源码检索

负责人核对候选目录后选择“发布快照”。发布时复核基准、原件和索引，同一事务切换该来源并生成项目修订。旧候选需重新导入。获得来源授权的成员可以查看目录、语言和技术依据，输入中文搜索，或按符号、来源、相对路径与所属类定位。每次最多读取 60 行、16 KiB。

纯源码项目可进入问答。源码导览保留待办，pi 的源码工具将在阶段十六接入。历史引用复验使用隔离的测试回答。复验及限制见[验收说明](deploy/acceptance.md)。下文保留各阶段当时的状态。

## 阶段十四 · 静态解析源码

导入确认后，文档 Worker 用服务预装的 Tree-sitter 解析 Python、JavaScript、TypeScript 和 TSX。候选目录显示每个文件的定义、片段、组件使用、局部错误行及解析复用情况。首次安装或升级请用 `uv sync --frozen` 同步依赖，迁移到 p125 并重启同版 Worker。旧候选不自动补算，重新导入可生成解析结果。

仅在同一来源内复用解析数据，移动后绑定新路径和版本。解码失败在预览排除。语法错误保留可信部分，解析进程故障阻止候选就绪。只供提交该批次的现任负责人核对。没有源码发布、检索、问答或模型外发。复验使用 `pwsh -NoProfile -File tests/acceptance.ps1 -Step parsing`，见[手测说明](deploy/acceptance.md)。

## 阶段十三 · 候选快照与技术栈

负责人在资料管理中确认项目后，文档 Worker 按文件保存私有版本。进度达到候选就绪时，可以在当前面板查看目录、语言统计和技术栈证据。没有发布到项目修订、检索或问答，成员不能读取候选。新候选不会自动成为下一批的比较基准。演示中的“港口对照 v1”单独指定了四份真实原件。

按清单路径核对依赖分组、声明与锁定版本、启动入口、服务、镜像和路由。部署配置不能证明服务已运行。源码引用仅有人工标注测试，当时未自动分析源码依赖。导入内容不执行、不外发。手工文档流程保持独立。

本机从仓库根使用 `pwsh -NoProfile -File tests/acceptance.ps1 -Step snapshots` 运行后端与浏览器专项，手测用 demo，完整回归用 full。运行环境和操作步骤见[验收指南](deploy/acceptance.md)。

## 阶段十二 · 本地项目预览

负责人在“源码来源”启用本地目录或 ZIP，在“导入项目”选择对应来源并上传暂存。手工 Markdown 仍走“追加文档”，漏传旧文档会保留。项目目录不会自动上传。ZIP 会整包传给本机服务，打包前请移除秘密和无关目录。默认保留归档顶层，如需去掉一层请明确填写目录名。

- 两端从 contracts/project-files.json 读取筛选规则。单文件 2 MiB，最多 1,000 个文件，合计 32 MiB。普通 ZIP 支持存储和 Deflate，包体最多 33 MiB，单项展开比最多 100 倍。排除项和读取失败不算缺失。敏感信息扫描只是一层辅助检查。
- 未确认批次保留 24 小时，可由创建人取消。逐项处理缺失文件后才可确认整套范围。阶段十二当时只登记请求并用固定摘要对照。当前处理方式见上文阶段十三。
- 本机在仓库执行 `pwsh -NoProfile -File tests/acceptance.ps1 -Step imports` 运行隔离专项。构建 Web 时先设 `$env:KH_DOCUMENT_TEST="1"`。手测用 demo，完整回归用 full，三者分开运行。详见[本机验收](deploy/acceptance.md)。

## 阶段十一复验

负责人进入项目后展开“源码来源”，可以登记和启停来源、配置可读成员、保存模型外发类别并查看历史。成员须同时具备有效项目资格和该来源授权。负责人默认可读启用的来源。项目成员移除后原授权消失，重新入组需重新授权。停用来源仅暂停读取，重新启用会沿用原有设置。

本阶段只登记来源与权限，不上传源码、连接仓库或发送源码给模型。手工 Markdown 继续使用原有规则。内部文件读取以 tests/fixtures/source-projects 的隔离样本核验。

在配好 .local 工具及测试生产构建的 Windows 本机，从 D:/KnowHub 运行 `pwsh -NoProfile -File tests/acceptance.ps1 -Step sources` 可验证样本与来源管理。将 sources 改为 93 可单独复跑首版基线，改为 full 可运行完整离线集成回归、浏览器及两项独立演练，改为 demo 可手动试用。请逐个运行，避免端口冲突。均使用临时库，退出后清理。演示看到账号和临时密码后访问 http://127.0.0.1:13004，按回车结束。

面向新人入项的项目知识问答服务。参阅[需求核对表](step-01-requirements.md)与[实施计划](../memory-bank/plan.md)。[试点原件](../1218Test)只读，测试使用 tests/fixtures 的副本。

| 目录 | 职责 |
| --- | --- |
| web/ | Next.js 页面与组件，业务数据经 FastAPI 获取 |
| backend/ | FastAPI 与 Worker 共享的 Python 后端 |
| backend/app/api/ | 浏览器 API 和内部工具回调 |
| backend/app/domain/ | 项目权限、版本和引用规则 |
| backend/app/knowledge/ | Markdown 解析、检索与导览 |
| backend/app/jobs/ | Celery、outbox 与恢复 |
| backend/app/db/ | SQLAlchemy 模型与数据库连接 |
| backend/alembic/ | 数据库迁移 |
| agent-runtime/ | 独立 Node.js 进程，仅运行 pi |
| contracts/ | Python 与 Node 共用的执行协议样本 |
| tests/ | 试点副本、虚构项目、测试及报告 |
| deploy/ | 开发、测试及部署配置 |

## 配置

从仓库根目录运行命令。Windows 本机开发与测试使用独立的 Docker 数据服务，应用进程运行在主机。生产由内网 Linux 独立注入配置。.env.example 只列变量名称和开发环境默认值，实际凭据不入库。仅本机模型测试进程读取 DEEPSEEK_API_KEY。

## 本地安装与检查

在仓库根目录使用 Python 3.13.18、uv 0.14.0、Node.js 24.24.0 与 pnpm 9.15.2。首次安装运行 `uv sync --locked` 和 `pnpm install --frozen-lockfile`。

- Python 检查用 `uv run --locked ruff check tests backend` 和 `uv run --locked ruff format --check tests backend`。测试用 `uv run --locked pytest -q`。
- TypeScript 与格式检查用 `pnpm run check`。
- 在 PowerShell 中运行 `.\tests\check-locks.ps1` 比较两次独立安装并测试检查器。临时环境保留于忽略目录 .local。

## Web

从根目录依次执行 `pnpm --filter @knowhub/web test`、`pnpm --filter @knowhub/web build`。首次安装浏览器运行 `pnpm exec playwright install chromium --only-shell`，再执行 `pnpm --filter @knowhub/web smoke`。测试使用临时本机端口运行生产构建，退出时关闭服务。手动查看可运行 `pnpm --filter @knowhub/web start`，访问 http://127.0.0.1:3000。

## FastAPI

`uv run --locked uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000` 启动业务 API。存活检查为 GET /health/live。运行 `uv run --locked pytest -q tests/test_api.py` 检查存活与错误格式。

## pi 运行进程

依次运行 `pnpm --filter @knowhub/agent-runtime build`、`pnpm --filter @knowhub/agent-runtime test`。手动启动用 `pnpm --filter @knowhub/agent-runtime start`。开发时在 127.0.0.1 提供 GET /health/live，默认端口 8787。

## 本地数据服务

开发和测试各自使用单独的 Compose 项目、命名卷、端口、凭据与数据库。只绑定 Windows 本机。生产配置由正式部署提供，本地脚本不接受生产地址。

| 环境 | Compose 文件 | MySQL | Redis | 数据库及应用用户 |
| --- | --- | --- | --- | --- |
| 开发 | deploy/development.yaml | 13306 | 16379 | knowhub_dev |
| 测试 | deploy/test.yaml | 13316 | 16389 | knowhub_test |

开发时在本机进程环境设置三个独立随机值 `KH_DEV_ROOT_PASSWORD`、`KH_DEV_MYSQL_PASSWORD`、`KH_DEV_REDIS_PASSWORD`，再运行 `docker compose -f deploy/development.yaml up -d --wait`。保留本地开发凭据以复用开发卷，不要提交到仓库。

安装 Docker Desktop 且本地 Linux 容器引擎就绪后，可以在独立 PowerShell 进程运行 `pwsh -NoProfile -File deploy/check-test.ps1`。该脚本仅为本次测试随机分配 Compose 项目、凭据与卷，重启并核验后移除本次临时容器和卷。仅支持本机 Docker 命名管道。运行前确保两个测试端口空闲。

常规 pytest 不连接数据库。显式集成测试只在 KNOWHUB_INTEGRATION=test 下连接固定测试端口，并读取 KH_TEST_MYSQL_PASSWORD 和 KH_TEST_REDIS_PASSWORD。tests/restart_probe.py 在重启前写入一次性标识，重启后以新连接校验 MySQL 提交记录及两个 Redis 逻辑库同名键的值，最后清理探针。

## 协议与本地模型探测

按 [协议说明](contracts/README.md) 检查跨语言消息。Python 运行 `uv run --locked pytest -q tests/test_protocol.py`。Node 先执行前述 build 再执行 test，涵盖共享样本、存活测试与受控模型测试，不发送付费请求。

只有独立的 `node agent-runtime/test/probe/live.mjs` 会请求官方 deepseek-flash。它从进程环境读取 DEEPSEEK_API_KEY，只发送固定的合成提示、只读工具定义和测试代号。不会上传项目文件。没有密钥时返回 missing_key。成功需观察一次工具成功事件、文本增量及底层 abort 信号，且中止后无新正文。没有对外开通模型接口。

- agent-runtime/test/probe/pi.mjs 运行 pi，限制官方地址、模型、最多两次 HTTP 请求和每次 512 个输出 token，关闭自动重试和重定向。live.mjs 只输出固定状态与计数。test/model.test.mjs 在本地替换 HTTP 响应，复用真实的 pi 执行逻辑。
- agent-runtime/test/probe/budget.mjs 以百万分之一元为单位，在发送前独占写入仓库 .local/deepseek-costs.json。累计上限为 30 元。保留该文件，后续真实调用须共用预算。独占锁冲突、日志损坏或额度不足时不发送。异常退出遗留锁须核实无在途调用并对账后处理。
- 按 [DeepSeek 官方价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/) 2026-12-19 的高峰未命中输入 2 元、输出 8 元每百万 token 估算。每请求按 1,048,576 输入和 512 输出保守预留 2.101248 元。用量完整时记录 token 数和费用上界，取消或缺用量时保留整笔预留。预留不能当作实际账单，价格变化前后须按官方账单校准。
## 阶段二 · 本机运行与复验

本段取代前面 Web 章节的占位首页与独立 smoke 说明。Python 进程要求显式设置 APP_ENV 和对应环境的 MySQL 密码。应用启动不会自动建表。开发数据与测试数据应分别使用 deploy/development.yaml 和 deploy/test.yaml 的独立实例。下列命令在仓库根目录运行。

### 开发账号

先按上文启动开发库，并在两个终端执行本机工具激活脚本（本机为 `. .\.local\activate.ps1`）。API 终端保留 KH_DEV_MYSQL_PASSWORD。首次使用空开发库时按顺序执行以下命令。

```powershell
$env:APP_ENV = "development"
$env:KH_ORIGIN = "http://127.0.0.1:13000"
$env:PYTHONPATH = "$PWD\backend"
uv run --locked alembic upgrade head
uv run --locked python -m app.bootstrap
uv run --locked uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

初始化只执行一次，隐藏输入临时密码。账号统一小写，允许 1 至 64 个英文字母、数字和 _.@-，密码 12 至 128 位。新账号和重置账号需改密。另一个终端运行 `pnpm --filter @knowhub/web build`，然后运行 `pnpm --filter @knowhub/web start --port 13000`，访问 http://127.0.0.1:13000 。本机 Next.js 将 /api 转发到回环地址的 8000 端口。正式部署由网关将 /api 直接转给 FastAPI，设置 APP_ENV=production、精确的 HTTPS KH_ORIGIN（不含结尾斜线）、KH_DB_HOST、KH_DB_NAME（与用户名相同）和 KH_DB_PASSWORD。

### 测试

在独立终端使用已启动且无业务数据的测试实例，设置 KH_TEST_MYSQL_PASSWORD。不要与手动验收或其他测试并行，测试会清理本轮写入的数据。先完成前端生产构建并安装 Playwright Chromium。

```powershell
$env:APP_ENV = "test"
$env:PYTHONPATH = "$PWD\backend"
$env:KNOWHUB_INTEGRATION = "test"
uv run --locked alembic upgrade head
uv run --locked alembic check
uv run --locked pytest -q tests/test_phase2.py
pnpm --filter @knowhub/web test
pnpm --filter @knowhub/web smoke
```

人工复验用 `uv run --locked python tests/phase2_web.py --manual`。仅绑定 127.0.0.1，需空闲端口 8000 和 13000。终端会显示两个虚构账号的随机初始密码，有效期为本次演示运行期间。lin 首次改密后拥有两个项目，yu 未加入项目。在终端按回车结束并清理。请勿复用真实密码。详情见[阶段二报告](tests/reports/phase-2.md)。

### 接口约定

浏览器先 GET /api/auth/csrf，保留 Cookie。写操作携带相同 Origin 和 X-CSRF-Token，值为响应的 csrf。登录每账号每分钟 5 次、每来源地址 60 次，成功清除账号计数。代理部署需正确设置可信代理与转发地址。Cookie 有效期 8 小时。HTTP 本地调试例外只限回环来源，生产 Cookie 始终 Secure。

| 入口 | 操作 |
| --- | --- |
| /api/auth | POST /login 接收 account、password，GET /me，POST /password 接收 old_password、new_password，POST /logout |
| /api/admin/users | POST 创建，POST /{uid}/reset 接收 password，POST /{uid}/disable 停用 |
| /api/admin/projects | POST 接收 name、可选 description、owner_id，PUT 或 DELETE /{pid}/owners/{uid} 指定或移除负责人 |
| /api/projects | GET 本人列表，负责人 GET /{pid}/members 查看成员，PUT 或 DELETE /{pid}/members/{uid} 增删普通成员 |
| /api/projects/{pid}/conversations | POST 接收可选 title 的 JSON 对象，GET 读取本人列表，GET /{cid} 读取详情 |

工作区展示项目、导览、提问入口与资料库。账号、项目、成员、模型与运行状态管理页面已在阶段八接通。

## 阶段四 · Markdown 资料库

API 和 documents Worker 需要相同的 KH_DOCUMENT_ROOT 绝对路径，指向支持硬链接的非公开私有卷。MySQL 使用 ngram_token_size=2，关闭 innodb_ft_enable_stopword。按 uv.lock 和 pnpm-lock.yaml 安装，执行 Alembic upgrade head。启动 app.jobs.outbox 和 app.jobs.worker:app 的 documents 队列。documents 队列同时处理 import 与 overview。

负责人选择文件或文件夹，预检和确认各传一次。路径区分大小写，选中的最外层目录不计入路径。默认 5 MiB/文件、100 项和 50 MiB/批，可用 KH_FILE_BYTES、KH_FILE_COUNT、KH_BATCH_BYTES 调整。重名请修正后重新预检。未上传路径保留，删除只退出当前资料，恢复生成新版本。试点原件请勿修改。

在显式隔离的空测试库、专用 Redis 与测试环境变量就绪后，运行 python -m pytest tests/test_phase4.py。PowerShell 设置 $env:KH_DOCUMENT_TEST='1' 后运行 pnpm --filter @knowhub/web build，再运行 python tests/phase2_web.py --documents 进行 Playwright 回归。加 --manual 可手测，回车后销毁演示数据。端口 13004、18004，单独使用 web/.next-documents。见 tests/reports/phase-4.md。

## 阶段五 · 快照检索和模型验证

在空测试库升级到 head 后，先运行 `pnpm --filter @knowhub/agent-runtime build`，再按原有集成测试配置运行 `python -m pytest tests/test_phase5.py -v`。该套件启动独立 Node 子进程，模型响应和费用记录隔离。只有单独指定 tests/phase5_live.py、KH_LIVE_PROBE=yes、DEEPSEEK_API_KEY 和独立测试环境才执行该文件中的付费探测。保留 .local/deepseek-costs.json 共享账本。见 [阶段五验证](tests/reports/phase-5.md)。

- 项目成员用 POST /api/projects/{pid}/search 提交 query，可选 limit 和当前 revision。旧修订返回 409。证据整理由 Python 的 retrieve 调用，工具通过受保护的 Worker 通道回调。
- 系统管理员用 GET 或 POST /api/admin/models 查看掩码或创建新版本。写入字段为 provider、address、model、key。仅 deepseek、https://api.deepseek.com、deepseek-flash 允许实测。按顺序 POST /api/admin/models/{version}/test 和 /enable。新建版本不会自动启用。已启用版本复测如收到探测失败结果，会清除其验证与启用状态。
- API 和 Worker 共用 KH_MODEL_MASTER_KEY，使用 Fernet 生成并独立备份。另为 KH_SERVICE_KEY 和 KH_EXECUTION_KEY 分别生成 32 字节随机值，编码为 64 位十六进制字符串，供 API、Worker 和 Node 共享。禁止在代码或日志中记录这些值。Node 用 PORT，API 和 Worker 用 KH_RUNTIME_PORT，默认回环 8787。仅向 Node 提供两把内部服务密钥、端口与必要运行环境。启动命令为 `pnpm --filter @knowhub/agent-runtime start`。

## 阶段六与七 · 问答、引用与新人导览

迁移到 p67，按锁文件同步依赖并重新构建 Node 和 Web。运行 app.jobs.outbox，分别启动 app.jobs.worker:app 的 answers 与 documents 消费者。Worker 需要 API 同一套模型主密钥、内部服务配置、原文目录和测试库连接。Python 通过回环 /internal/run 启动、轮询并响应 pi 工具调用。Node 只持两把内部认证密钥。对外只开放 Web 与 /api。

- 管理员在项目列表页打开模型配置。每个版本先测试再启用。真实主进程共用限额账本，避免在真实环境误用测试脚本。
- GET /api/projects/{pid}/guide 读取共享导览，失败时负责人可 POST /retry 到该路径下。提问 POST /api/projects/{pid}/conversations/{cid}/questions，字段为 request_id 和 question。202 返回 id，GET /api/jobs/{id}/stream 支持 after 与 Last-Event-ID，POST /api/jobs/{id}/stop 可停止。正式段落的 refs 经 GET /api/jobs/references/{key} 读取。
- 离线集成测试沿用本机空测试库与专用 Redis。运行 python -m pytest tests，生产构建与浏览器入口见阶段四。测试入口使用独立模拟模型和临时账本，禁止输入真实密钥。详见[阶段六、七验证记录](tests/reports/phase-6-7.md)。


## 验收与运维

[首次使用和本机手测](deploy/acceptance.md) · [52 条需求追踪](tests/reports/traceability.md) · [真实题集](tests/fixtures/questions.frozen.json) · [模型评阅](tests/reports/pilot-review.md)。

本机独立复验入口为 tests/acceptance.ps1，依赖本机私有工具目录，使用全新临时数据，不产生付费请求。日常 pytest 不执行付费题集。付费实测必须明确指定 tests/phase9_live.py，确认资料外发授权、剩余额度与账本后再设置 KH_LIVE_PILOT=approved。实测将写入评测结果，复跑前保留原始报告。

管理员页面展示审计与失败状态。运维在持有数据库只读访问权限且可读取专用账本的维护环境运行 python -m deploy.metrics .local/deepseek-costs.json，查看最终成功或失败的任务数、失败比例及最后一次执行平均秒数（秒级精度，不含排队）。model_reservations 是账本记录数，包含未结预留，不能据此认定实际扣费。
