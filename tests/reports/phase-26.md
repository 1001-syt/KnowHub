# 阶段二十六 · 普通会话与项目取证

基线为 516aa50。2026-12-31 至 2027-01-01 在独立检出中验证，MySQL 与 Redis 使用临时实例。浏览器连接真实 API、队列、两个独立 Worker 和本地受控模型。未发送付费模型请求。未将原工作区已有的界面编辑打包进交付。

## 2027-01-01 联合验收结果

Python 150 项全部通过（208.81 秒），其中包括本阶段 12 项。Playwright 10 项全部通过（1.8 分钟），含下表连续操作、文档导入、导览、源码问答、个人历史、换版、停止、重试、撤权、管理员至新人流程及私人研究。隔离验收入口共 356.54 秒，审计标记检查通过，结束时 42 张业务表及 Redis 均已清空。pi 56 项和 Web Jest 8 项通过。pi、常规 Web、隔离 Web 构建、TypeScript、Prettier、Ruff、冻结清单及 228 项运行文件摘要均通过。

下表所列操作均通过。结论限于开发自测，真实模型质量、费用、现场部署及独立签收仍待验。

## 普通成员连续操作

浏览器样本由负责人在统一甲、统一乙中分别导入。方案与决策使用相同模块名，配置键相同但取值不同。以下由 reader 账号操作。行号从 1 开始，指向原始版本。未登记日期的资料显示未知。

| 本轮输入或操作 | 实际查询范围 | 实测结果 |
| --- | --- | --- |
| 登录当前方案 | 统一甲 | 生效文档 check252-0.md 第 2 行，登录采用单点认证 |
| 为什么选它？ | 统一甲，继承登录 | 已确认决策 check252-1.md 第 1 至 4 行，减少重复验证 |
| 登录何时上线 | 统一甲 | 研发记录 check252-2.md 第 1 行，2026-12-01 |
| 登录超时有什么经验 | 统一甲 | 已批准故障分别给出连接池耗尽、证书变更，保留两个事件 |
| 跨项目比较生产 login.timeout 配置 | 取消，以及仅选统一甲 | 两次均没有创建研究 |
| 确认选择统一甲和统一乙 | 仅两个勾选的项目 | 私人研究创建一次，生效文档分别为 30s、60s，运行实值未核实 |
| 返回后查询生产 login.timeout 配置，追问测试环境呢 | 统一甲 | 30s、90s，普通历史没有对照值或研究问题 |
| 登录当前方案、支付何时上线 | 统一甲 | 方案原文仍能打开，支付缺少日期和状态 |
| 登录当前方案、何时上线 | 统一甲 | 分别展开方案和上线行。负责人换版后成员重新登录，旧版本和更新提示同时可见 |

## 服务器复验

- 253 至 255 核对环境切换、全新会话、同名定义、复合问题顺序、去重及查证行段。仅源码时回答实现，方案、决策和上线缺证。初测发现目录 a 误匹配 calc，按完整名称匹配后复验。
- 256 在读取和发布之间废弃经验依据、替代方案和改变冲突处理。三个任务均取消，重新提问采用新状态，旧答案未改变。发现配置行被误当作方案，已增加排除和回归保护。
- 257 三个入口使用同一成员，比较 31s、业务日期 2025-02-01 与引用，对照项目 68s。初测环境名与英文键相连造成测试值混入，已补分隔。另一个失败源自样本未授予普通成员来源权限，显式授权后复验。
- 258 两模块共享 4 次正文读取、32768 字节和 90 秒。完整预算能补到 beta 返回 222，限到两次仅 beta 未核实，行段互不重叠。
- 259 在发布入口输入“已完成开发、已上线”，仅前句有依据。保留开发引用并单列上线未核实。篡改项目、版本、行号和原文均被挡住。
- 262 受控接收端在第二项目缺外发许可时，主请求、补读和修复均未收到数据。原文要求读取第三项目时只有已选两项目被读取。第二次读取后在同一事务模拟撤权，未发生第三次读取或发布。
- 263 在源码工具实际返回后注入模型超时，使用本人引用接口回读 core.py 的 return 42，结果提示超时、结论未核实。纯文档模型原有重试与失败逻辑另行回归。

## 边界及回退

显式中文问法、英文标识符、可识别日期和结构化业务资料由规则核对。未把任意自然语言推理、复杂跨函数行为或运行实值列为已验证。复合源码题按可见候选和预算分配读取。业务摘要以可见项目资料及业务事件版本为单位，同项目其他记录变化也可能要求重查。原有普通文档和单一源码工具流程继续保留。存储仍为 p241，42 张业务表。新增字段位于回答及研究 JSON 中，未修改历史数据。回退到上版时旧版界面无法显示新式原文，且旧版不理解新引用的来源授权。应先暂停入口、排空运行任务并保留新版读取鉴权，或按原备份流程恢复整套一致的应用与数据。

## 复跑

在具有本机隔离工具的干净检出中，先启用 .local/activate.ps1 并安装锁定依赖。以下命令使用专用端口及受控模型，首次运行前确认端口空闲。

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
$env:KH_UNIFIED_CASES='tests/test_inquiry.py tests/test_phase26.py tests/test_phase6.py tests/test_phase7.py tests/test_source_agent.py tests/test_source_guide.py tests/test_knowledge.py tests/test_phase25.py tests/test_reading.py tests/test_multilingual.py tests/test_phase4.py::test_40_pilot tests/test_phase4.py::test_41_replace tests/test_phase4.py::test_42_read tests/test_source_release.py::test_130_definitions tests/test_source_release.py::test_134_history tests/test_source_release.py::test_135_invalidation tests/source_study.py::test_178 tests/test_freeze.py tests/test_delivery.py'
$env:KH_WEB_TEST='252 |251 |231 |资料导入、版本、成员权限与安全阅读|71–72 |73 个人|74 历史|78 空状态|80 管理员|143 146 '
./tests/acceptance.ps1 unified
```
