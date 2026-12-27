# KnowHub 本机验收指南

## 阶段十九 · 2026-12-28

在仓库根载入 `. .\.local\activate.ps1`，运行 `pnpm --filter @knowhub/agent-runtime build`。设置 `$env:KH_DOCUMENT_TEST="1"` 后运行 `pnpm --filter @knowhub/web run build`。

- 运行 `pwsh -NoProfile -File tests/acceptance.ps1 -Step development` 启动隔离 MySQL、Redis 和受控模型测试。设置 `$env:KH_DEVELOPMENT_WEB="1"` 后同一命令也运行 Playwright 149 和 161。
- 完整回归使用 `-Step full`，请不要同时运行其他占用测试端口的验收。冻结题第 12 题使用完整 release-notes.md 和独立 Worker。测试无需私有仓库令牌或外部模型密钥。
- 验证范围、已知限制及平台接口见[阶段十九报告](../tests/reports/phase-19.md)。

## 阶段十八 · 2026-12-27

p155 共 40 张业务表。按下文阶段十三方式准备 runtime 和测试 Web。设置 `$env:KH_REMOTE_WEB="1"` 后运行 `pwsh -NoProfile -File tests/acceptance.ps1 -Step remote` 验证平台模拟、同步、权限和浏览器存储。KH_REMOTE_WEB 设为 all 时复跑专项及所有浏览器用例。完整离线回归使用 full。所有数据库测试均独占临时实例端口，依次运行。

获准匿名联网时另运行 `pwsh -NoProfile -File tests/acceptance.ps1 -Step live_repositories`。使用 GitHub octocat/Hello-World 和 GitLab gitlab-org/gitlab-test，不读取开发仓库凭据，不推送测试内容。对照当前默认分支与另一已有分支的固定提交、清单和样本正文，核对断开后拒读。远端样本会变动，记录当次版本即可。见[报告](../tests/reports/phase-18.md)。

## 阶段十六与十七 · 2026-12-27

本机 p147，38 张业务表。按阶段十三设置环境，构建 agent-runtime，并在设置 `$env:KH_DOCUMENT_TEST="1"` 后构建 Web。运行 `pwsh -NoProfile -File tests/acceptance.ps1 -Step sourceqa`。完整回归用 full。均使用临时实例、独立进程和受控模型。

1. 用 demo 启动，editor 打开“源码问答验收”，新增来源，导入只含 core.py 的目录。示例内容为 `def calc(): return 171`。确认范围并发布，让 reader 可读。默认禁发，reader 仍能从推荐阅读入口核对原文。
2. 只对本机隔离样本授权“路径与符号”和“源码片段”。reader 提问“calc 如何实现”，打开引用。editor 将同一函数返回值改成 272，再次导入并发布。reader 追问“现在返回什么”，新旧引用分别为 272 和 171。
3. observer 是无来源授权的项目成员，不能打开上述私人引用或读取该来源。撤销 reader 后复查目录与旧链接。自动化复验详见[阶段报告](../tests/reports/phase-16-17.md)。

## 阶段十五 · 2026-12-27

迁移头 p133，37 张业务表。先按阶段十三说明完成本机测试构建。在仓库根执行 `pwsh -NoProfile -File tests/acceptance.ps1 -Step release`，自动验证步骤 126～135 和浏览器用例 129、134。完整回归使用 full。临时实例独占端口，请依次运行。

1. 运行 demo，用 editor 登录“资料演示”。新增目录来源，导入 tests/fixtures/parser-sample，确认范围。在候选就绪后选择“发布快照”。
2. 在“项目源码与技术栈”展开项目目录，检查四种语言及 partial.js 的第 2 行错误。输入“登录”查找源码，或勾选“精确定位”输入 login，所属类填 Gate，查看 gate.py 原文。
3. 用独立浏览器以 reader 登录。未授权时不应看到该来源。editor 在来源管理中授权后，reader 能查看并搜索。撤销后再次查询应无结果，目录会在下次刷新时消失。
4. 更新、移动与删除后的私人引用使用自动用例 134。隔离脚本仅在专项和完整回归中预置已校验回答，不提供创建测试回答的生产接口。详见[验证报告](../tests/reports/phase-15.md)。

## 阶段十四 · 2026-12-27

当前迁移 p125，35 张业务表。在本机 D:/KnowHub 使用下节的构建方法，先执行 `uv sync --frozen`。运行 `pwsh -NoProfile -File tests/acceptance.ps1 -Step parsing` 做专项验证。完整回归改用 full。手测另行运行 demo，勿并行占用相同端口。

1. 用终端显示的密码以 editor 登录，进入资料演示，新增一个本地目录来源。在“导入项目”中选择 tests/fixtures/parser-sample，指定新来源，暂存并确认整套范围。
2. 展开候选目录。四份均显示本次解析。gate.py 有 2 个定义，types.ts 有 3 个定义，page.tsx 有 1 处组件使用。partial.js 故意保留第 2 行语法错误，应显示部分解析和 1 个有效定义。
3. 将原目录再次导入同一来源，四份均显示复用解析。另以 reader 登录，应无候选入口。演示终端回车清理。界面仅核对汇总信息，具体符号和行段由自动测试核对。

详见[阶段十四记录](../tests/reports/phase-14.md)。以下保留各阶段当时的验收标准。

## 阶段十三 · 2026-12-27

阶段十三迁移 p113，共 34 张业务表。先在仓库根载入 `. .\.local\activate.ps1`，构建 agent-runtime，再设 `$env:KH_DOCUMENT_TEST="1"` 后执行 `pnpm --filter @knowhub/web run build`。已有本轮测试构建可直接复验。

运行 `pwsh -NoProfile -File tests/acceptance.ps1 -Step demo`。等待临时地址和密码，使用 editor 登录并进入资料演示。仅使用隔离样本。不要运行样本中的脚本。

1. 导入项目，选择 tests/fixtures/source-projects/harbor/v2。选“港口对照 v1”，上传暂存。保留 legacy.py，移除旧的 服务/站点.py。勾选整套确认后等待 4/4，展开候选目录。应见 4 份 Python 文件，调度/站点.py 标有移动来源。
2. 新增本地目录来源，选择 tests/fixtures/stack-sample，指定新来源并确认。技术声明可切换两个 package.json。核对 react 的两个不同版本、httpx 的声明及锁定、ruff 的开发分组。部署配置单列 proxy、api、db 和路由，db 的镜像未知。源码引用区应说明尚未自动分析。检查损坏清单的行号。
3. 用独立会话以 reader 登录，不能管理导入或阅读候选。演示终端按回车清理。一次只运行一个实例。将 demo 改为 snapshots 运行阶段十三专项，改为 full 运行完整离线回归及恢复演练。

详见[阶段十三记录](../tests/reports/phase-13.md)。下文保留旧阶段验收时的预期。

## 阶段十二 · 2026-12-27

p107 共 32 张业务表。运行 `pwsh -NoProfile -File tests/acceptance.ps1 -Step demo`，用 editor 进入“资料演示”。在“导入项目”中选择 `tests/fixtures/source-projects/harbor/v2`，指定“港口对照 v1”并上传暂存。应看到新增、修改、未变各一项，缺失两项。逐一选择保留或移除，观察退出检索清单，勾选核对后确认。看到待处理任务编号即为本阶段终点。确认不改变对照摘要。

再次选择目录或单独登记 ZIP 来源，暂存后点“取消暂存”。用 reader 检查没有项目上传入口。按回车结束临时环境，再运行 `-Step imports` 专项或 `-Step full` 完整回归。详见[阶段十二报告](../tests/reports/phase-12.md)。

## 阶段十一 · 2026-12-26

阶段十一版本 p97 有 30 张业务表。使用本机 Phase11.cmd 或在仓库运行 `pwsh -NoProfile -File tests/acceptance.ps1 -Step demo`，用 editor 打开“资料演示”中的“源码来源”。添加一个目录来源，给 reader 授权后撤销。打开“模型外发”，检查初始四项全关，只勾选“文档”保存，再全部关闭。变更记录应依次出现版本 1 与 2，最新在前。按回车退出，确认业务表和队列为空。自动复验可用 Verify11.cmd 或 -Step full。两者共用 13326、16389、13004 和 18004，请分开启动。只用虚构数据。详见[本阶段报告](../tests/reports/phase-11.md)。

## 首版 p67 历史指南

2026-12-20 · 步骤 92 · 本机自测版，等待用户验证

## 先选验收方式

- **亲手试用**。双击本轮 Windows 交付目录的 KnowHub.cmd，等窗口显示 http://127.0.0.1:13004 和本次临时密码。打开该地址，保留终端窗口。脚本复用阶段八的离线演示入口，所以窗口可能显示 73–80。演示模型只适合配套样本，不产生真实费用。
- **自动复验**。双击 Verify.cmd。它使用临时空 MySQL 与 Redis，从零执行数据库迁移，用无头浏览器完成三种角色的新人流程。应看到测试通过、26 张表为空、Redis 为 0 键。运行后窗口会暂停供查看。勿同时启动两个入口。
- 两个入口都只适配这台 Windows 机器，依赖 D:/KnowHub、仓库 .local、已有依赖和本机浏览器工具。开始前先结束旧演示。自动复验需 13326、16389、13004、18004 空闲，手测需 13336、16399、13004、18004 空闲。不要在测试环境上传实际工作材料或填写真实密钥。

## 手动核对

1. 用 editor 和终端临时密码登录，进入“资料演示”。本次选文件上传 v1/路线.md，预检应为新增，确认导入。等待新人导览出现“北岸”，点引用核对原文。
2. 在隐私窗口用 reader 登录同一项目，检查没有成员管理和删除入口。问“天枢在哪里”，等正式答案出现，点击引用查看北岸。负责人在自己的历史里看不到这个问题。
3. 回到 editor，仍用选文件上传 v2/路线.md，保持文件名不变。应预检为替换。生效后让 reader 刷新，追问同一问题，答案应为南岸。旧引用显示已有更新，仍能读北岸。
4. 在 reader 输入“天枢重试样本92”，第一次预期出现模拟模型错误，点击重试后成功。输入“天枢等待停止”，出现停止按钮后点击停止，再次发问应能正常提交。
5. 用 editor 删除本次测试文档。刷新 reader 后当前资料不再有这篇文档，旧引用显示已删除且仍能定位两个版本。用 manager 登录可查看账号与运行状态，未加入项目时看不到私人问答。
6. 在启动窗口按回车，等服务停止。仅关闭浏览器不会清理。测试数据随演示结束清除，两份本地样本和真实费用账本保留。

如发现异常，请反馈步骤编号、账号、预期和实际现象。请勿提供密码或模型密钥。

## 首次正式使用

运维按 deploy/release.md 准备内网域名、TLS、持久化目录、应用密钥和独立数据库，备份与恢复见 deploy/recovery.md。管理员只在空用户表初始化一次，首次登录改密。每人一个账号，密码 12–128 个字符。管理员创建负责人和新人账号，创建项目并指定负责人，负责人再添加普通成员。移交前始终保留至少一位有效负责人。

管理员在模型配置中选择 deepseek，地址 https://api.deepseek.com，模型 deepseek-flash。输入服务端密钥，保存、测试、启用。密钥页面仅显示掩码。创建新配置需重新测试，失败时先检查密钥、网络、服务认证和预算。生产只将批准的资料交给模型。问题、近期必要上下文和检索片段会发送给服务商，导览可能分批处理项目内全部有效资料。不要混用真实服务和手测入口。

负责人手工从飞书导出或从 Git 工作区整理 UTF-8 Markdown，去除密钥和未批准的资料，补全业务日期、冲突与替代关系。每文件默认 5 MiB，每批最多 100 个、总计 50 MiB。上传文件夹去掉所选根目录。相对路径区分大小写，内容不变不会新增版本，未选中的旧文件继续有效，移动后需手工处理旧路径。确认删除只撤出当前资料，已有历史引用仍保留。外部图片和附件不会下载。

## 验收结论和范围

- 真实模型试点 11/12（91.7%），边界 3/3。第 12 题遗漏日期不明提示。步骤 89–91 按计划不适用。具体题目、判分与出处见题集审核.md、逐题评阅.md，评阅由开发助手完成。
- 正式 Linux 七服务构建、干净启动、整栈重启、镜像回退、企业证书、VPN 内外访问仍待现场验收。真实费用账本记录保守用量与未结预留，未核对供应商实扣明细。此次不作正式上线签收。
- 交付包中的 tests/reports/traceability.md 对照全部 52 项需求，tests/reports/phase-9.md 列出本轮验证。部署目录中的 release-files.sha256 可从仓库根校验。源码包不含本地账号、服务端凭据、运行卷、真实账本、依赖或已构建镜像。
