# KnowHub 单机发布与回退

## 验证边界

Windows 测试入口在 D:/KnowHub。载入 .local/activate.ps1 后使用仓库 .venv，设置 PYTHONPATH 为仓库 backend，PYTHONUTF8 为 1。当前本机用隔离的 MySQL、Redis 原生实例运行，严禁对开发或生产库运行测试。其他机器按 README 安装锁定依赖。开发测试配置分别在 deploy/development.yaml 和 test.yaml。生产 Linux 运行情况、真实内网域名、证书和 VPN 仍待现场验证。

本轮本机构建与静态检查从仓库根目录执行。

```powershell
pnpm run check
pnpm --filter @knowhub/agent-runtime build
pnpm --filter @knowhub/agent-runtime test
pnpm --filter @knowhub/web test
$env:KH_DOCUMENT_TEST="1"
pnpm --filter @knowhub/web build
```

已迁移专用空库且已设置测试凭据、APP_ENV=test、KNOWHUB_INTEGRATION=test 后运行。完整恢复演练和收费试点单独启用。

```powershell
.venv\Scripts\python.exe -m alembic check
.venv\Scripts\python.exe -m pytest tests -q
.venv\Scripts\python.exe tests/phase2_web.py --documents
```

## 发布材料

- 以 release-files.sha256 对照本次代码、锁文件与部署文件。Python 3.13.18、uv 0.14.0、Node 24.24.0、pnpm 9.15.2、pi 1.10.0，应用以 KH_RELEASE 标记 knowhub-python、knowhub-web、knowhub-pi。Nginx 1.30.0-alpine、MySQL 8.4.13、Redis 7.4.12-alpine。现场构建后登记镜像 ID 与不可变摘要，保留前一版镜像、配置和数据库快照，禁止复用发布号。
- Alembic p241，内部协议 v1，文档导览 guide-v1，源码导览 structure-v2。路径 NFC、区分大小写、UTF-8 Markdown、原文 SHA-256、按章节及千字符切块、MySQL ngram 2 且禁停用词。处理规则版本以 manifest 中 paths、markdown、split、indexing、evidence、prompt 的文件哈希为准。
- 发布前确认原文卷可由 UID 10001 写入并支持硬链接，单独的费用目录由 UID 1000 写入。开发验收期间只能使用同一本 deepseek-costs.json，不可通过换空卷重置额度。先停用旧调用端，转移经核验的账本，确保锁文件与未结算预留已核对。
- 在仓库外准备权限 0600 的环境文件。KH_RELEASE 为唯一发布标签，KH_LAN_IP 为内网地址，KH_DOMAIN 为证书域名（不含协议），KH_TLS_DIR 为含 fullchain.pem、privkey.pem 的绝对路径，KH_BUDGET_DIR 为费用目录绝对路径。KH_DB_PASSWORD、KH_ROOT_PASSWORD、KH_REDIS_PASSWORD 各用不同的高熵十六进制串。KH_SERVICE_KEY、KH_EXECUTION_KEY 各用独立 32 字节随机数编码为 64 位十六进制。KH_MODEL_MASTER_KEY 使用独立 Fernet 密钥。密钥由服务端生成保管，禁止放入构建目录或浏览器。
- 本机用测试变量运行 Compose config -q，Git Bash 检查三个脚本语法。正式部署下列流程尚未在 Linux 运行。先按 recovery.md 停写备份，限制网关 443 仅供内网和公司 VPN，禁止暴露其他端口。在单机上设置 KH_ENV_FILE 为环境文件的绝对路径，从仓库根运行 `bash deploy/release.sh`。脚本锁定发布、构建、停业务、等待数据服务健康、一次性升级、检查版本并启动。首次空库用同一个环境文件运行 `docker compose --env-file "$KH_ENV_FILE" -f deploy/production.yaml exec api python -m app.bootstrap`，交互创建首位管理员。
- 在正式入口检查证书链、登录与 CSRF、两个队列、导入、历史引用及断流重连，重启核对原文哈希。远程未连 VPN 应不可达，连入后无登录及无项目权限仍须拒绝。以上为上线条件，尚未签收。

阶段十二从 p97 依次升级到 p103、p106、p107。新增 source_stages 和 source_requests，sources 增加用于比较的摘要数据。源码暂存使用私有原文卷下独立的 project-stage 目录，不得公开挂载。旧版备份脚本仅打包 stage 和 versions。旧备份恢复前需单独核对在途批次，保留对应私有卷。

阶段十九从 p155 经 p157 升级至 p160，共 41 张业务表。先停写并备份 MySQL、原文卷与密钥，再一起更新 API、Worker、pi 和 Web。旧连接的日期字段为空，默认不导入研发记录。source_stages.records 保存受保护的记录正文，development_evidence 只存引用定位与校验摘要。新数据存在时用成套备份回退。单次记录总量最多 1000 条、4 MiB，平台分页或文件明细超限时应缩小范围再试。平台限流和缺失权限会影响同步。

阶段十八从 p147 经 p149、p153、p154 升至 p155。备份 MySQL、原文卷和 KH_MODEL_MASTER_KEY 后再升级。repositories 和 repository_grants 使用服务端加密保存连接与个人凭据。连接存在时禁止降级，回退须成套恢复升级前备份。隔离恢复库不要开放外连。

仓库接入默认关闭。在受保护的环境文件中设置 KH_REPOSITORY_APIS，可选 `https://api.github.com` 和 `https://gitlab.com/api/v4`，多个值用半角逗号分隔。生产网络默认隔离，获准后执行 `KH_REPOSITORY_NETWORK=1 bash deploy/release.sh`，以 repositories.yaml 给 API 与 Worker 增加单独的出站网络。后续 Compose 操作也使用两个 -f 参数。在出口仅放行获准主机 HTTPS。未使用仓库时保留默认网络和空名单。关闭前先暂停同步并断开连接。

阶段十六与十七从 p133 升至 p147。停写并备份数据库和原件，同步部署 API、Worker、pi 和 Web，确认迁移头再放行。source_guides 保存按权限划分的导览、未发布检查点及行段索引，按源码保护。guides 放宽为同一修订可按模型和提示词分开存储。回退演练仅限空的源码导览表且同一项目修订没有多份文档导览。已有这些数据时恢复升级前的备份。受控模型只在测试入口启用。

阶段十五由 p125 依次升至 p126、p127、p133。停写后备份数据库与原件，核对 MySQL ngram，升级迁移并同步部署 API、Worker 与 Web。source_hits 含源码片段，source_evidence 保存引用绑定。两表及其备份沿用原件访问边界。旧候选不自动补算，需重新导入。上线核对授权成员检索和撤权后拒读。含发布数据时从升级前备份恢复。

阶段十四由 p113 升到 p125，增加 source_analyses 和候选文件的解析摘要、故障与关联。先停写备份，再同步锁文件、迁移并启动同版服务。解析结果含受限源码派生信息，备份按原件权限保管。解析器通过服务 Python 的隔离模式加载，语法包必须安装到服务环境。不可依赖仓库目录或 PYTHONPATH 临时加载。已有来源任务时降级会被拦截，应整体恢复升级前备份。

阶段十三依次升级到 p109、p110、p111、p113。先停写并按 recovery.md 保留同一时点数据库与全部私有卷。p111 会将仍待处理的已确认请求登记到文档队列。升级前核对暂存是否齐全，启动同版 Worker 和投递器。候选不改变当前修订。当前备份包含 project-stage 与 versions/sources。含 source 任务时 p113 和 p111 会在降级前拒绝破坏性变更，需从升级前备份恢复。

## 失败处理

构建失败保留原服务。迁移非零退出不再开启业务。MySQL DDL 可能部分提交，不能只看版本号。保留故障目标与日志并关闭入口。若结构和规则与旧版完全兼容，切回上版代码、环境和对应镜像，禁止重新用新版覆盖旧标签。否则按 recovery.md 在空环境恢复同一时点数据库与原文，切回原应用密钥，撤销登录并复核成员，重建队列后再开放。禁止直接回退含业务数据的表或用 down -v 清卷。恢复点以后的写入须单独核对。

tests/release_drill.py 在全新临时库从 p66 升到当时的迁移头 p160，退到 p66，注入同名表导致迁移失败并验证启动脚本拦截，清除人为故障再升到当时的迁移头 p160。仅回退空检查点表和空来源相关表，保留独立标记数据。这只验证迁移和启动控制，尚未演练实机镜像切换。


阶段二十与二十一仍使用 p160。新解析缓存为 symbols-v4，静态关系版本 static-v1。按同一提交更新 API、Worker、pi、Web，旧快照再次导入并发布后才生成关系。查询仍受实时来源资格和外发策略约束。更换模型、导入自测源码或向外发送资料需另核授权范围。


## 阶段二十四 · 版本知识与私人研究

从 p160 升至 p220 后共有 42 张业务表。p241 只给历史经验的 JSON 补事件编号与歧义标记，表数不变。升级前备份并停旧写入端，升级后再一起切换 API 与 Worker，核对原编号、记录数和负责人待核项。回到 p220 时附加字段保留，旧代码不能理解新事件去重语义，回退期间暂停经验写入。如需恢复升级前状态，使用同一恢复点的数据库和原文卷。knowledge_entries 保存分类、生效状态、替代、关联、决策、经验、冲突记录、私人研究范围及答案。它包含原文片段及跨项目派生内容，数据库备份与导出须按所有依赖中最严格的权限保护。不要把单个项目的事件表切片交给项目成员。迁移前保留数据库与原文卷的同一恢复点。表非空时降级会中止。

应用、Web 与两类 Worker 应使用同一版本。API 向 answers 队列发送 knowhub.research 任务编号，研究范围与结果从 MySQL 获取。生产 Compose 的 Python 公共配置已提供 KH_REDIS_URL。升级后先用隔离账号检查普通项目问答、项目知识入口和两个已授权项目的私人研究，再撤销一个来源复查历史及导出。本阶段的命令与待验事项见[联合验收记录](../tests/reports/phase-24.md)。
