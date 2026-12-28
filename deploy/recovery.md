# 中断恢复

先暂停入口，核对数据库版本和原文卷，恢复 MySQL、Redis、pi、API 和 Worker，最后恢复网关。Redis 保留 AOF，丢失队列时从 MySQL 恢复，不复制其他实例的消息。不要清空共享 Redis。

- API 断开后重新登录或带 Last-Event-ID 续读。提交结果不明时使用原请求编号。
- Worker 的 outbox 进程每 5 秒查租约及排队记录，补齐缺行，已发出且十分钟未领取的任务重新投递。拥塞也可能引发重复投递，只有一个尝试能领取。检查 jobs、job_outbox、job_attempts 及两个队列的消费情况。
- Worker 失联时 pi 轮询租约 8 秒，MySQL 租约 30 秒，硬上限十分钟。旧尝试失败后重新提问，导览由负责人重试当前修订。导入检查已发布、失败及中断项，保留 stage、project-stage 和 versions，切勿删除历史文件。仅对可重试项发起重试。
- pi 不可用时先复核两端服务密钥和账本，再恢复执行。失败以 MySQL 为准。确认同一任务无重复结果，修订变化需重新取证。

源码任务由文档队列处理。租约过期后投递器会重新入队，总计最多三次，已有版本的文件无需重做。候选就绪后可以回收对应暂存。源码原件保存在 versions/sources 下。

## 停写备份与隔离恢复

1. 封闭网关及直接入口，等在途任务结束，停止 API、Worker、pi。记录发布号与 Alembic 版本。仅保留 MySQL 供备份，所有业务写入保持停止。另将预算账本、部署配置、证书及密码存入受控密钥库，恢复不能覆盖更新的累计账本。
2. 在受信维护环境使用同版代码、Python 锁定依赖与 MySQL 8.4 的 mysql、mysqldump。仅连接私网 MySQL，挂载真实原文卷，PYTHONPATH 指向 backend。设置 APP_ENV、KH_DB_HOST、KH_DB_NAME、KH_DB_PASSWORD、KH_DOCUMENT_ROOT 以及部署的三个应用密钥。用密钥库生成独立 Fernet 密钥 KH_BACKUP_KEY，和备份分开托管。备份目标必须在加密私有磁盘的全新目录。SQL 和原文依靠磁盘加密，manifest.enc 另加密应用密钥与文件摘要。
3. 从仓库根目录使用 deploy.snapshot 模块，动作 save 加全新目录路径。检查文件完整并进行恢复演练才视为有效备份。脚本会保存 stage、project-stage 和 versions。恢复时检查源码版本和仍生效的项目暂存摘要。早期备份缺少 project-stage 时应先核对原私有卷。Windows 的 tests/drill.py 和 tests/source_backup_drill.py 演练文档和项目原件的恢复。
4. 使用隔离网络、空 MySQL 库、空原文卷与空 Redis。指向新目标，提供 KH_BACKUP_KEY 和 KH_RECOVERED_KEYS（受限的新文件路径）。动作 restore 加备份目录路径。校验失败保持停服，丢弃失败目标后在另一全新环境重试。恢复会清除全部登录令牌并重置排队任务投递时间。恢复的主密钥需能解密配置，服务认证密钥可成对轮换。
5. 核对所有版本哈希、历史引用与现行文档。先按最新人员名单重新核对停用账号、改密与成员变更，防止回到旧授权。核对导览与未完成任务后启用投递器，过期任务按上节处理，再开入口。不要在两个环境同时消费同一队列或使用独立的费用账本。


## 源码索引离线复核

先核验备份清单，缺少文件时按异常中的相对路径查找同批备份，禁止用其它版本替代。恢复只指向空库和空卷，完成全部校验后才接通服务。使用同一发布版本，在恢复副本且停写时可在 SQLAlchemy Session 事务中调用 deploy.snapshot.rebuild(session)。它从不可变版本和已有解析结果重建已发布的 SourceHit，核对证据数量与重算的关系。遇到关系版本不匹配、原件缺失或计数变化时回滚并保持服务隔离。旧快照无关系图时保留原索引，先用原发布包恢复，另行重新发布资料。请勿对运行中的业务库执行演练。

隔离演练见 tests/source_backup_drill.py 的 test_179_upgrade_and_rebuild。覆盖 p67 旧文档、p160 两次发布、故意缺件、空库恢复、成员与更新／移动／删除的旧引用。
