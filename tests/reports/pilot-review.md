# 固定试点逐题评阅

2026-12-20 用户审题后冻结。模型为官方 deepseek-flash，配置、问题、原文定位和代码哈希见 tests/fixtures/questions.frozen.json。仅外发授权试点资料和隔离样本中命中的片段、问题和追问上下文。测试库直接激活本次加密配置，管理员探测另见阶段五。通过真实 pi 和生产回答处理器串行运行，未经 Celery 排队。阶段九评阅由开发助手逐项核对，用户最终验收待办。

首轮第 1 题及诊断复测均因引用校验失败被拒绝。将本轮证据映射到短编号，严格反查后按原校验规则发布。题集、提示词、服务地址及模型未变。修复后整组重跑，原始输出、引用块起始行与耗时见 pilot-results.json。原始数据库已按要求清理，历史测试编号仅用于该报告内对照。

表内通过表示关键事实正确、无关键遗漏、属于对应项目且有原文支持。原文范围按固定 Markdown 行号，长列表的块起始行可能早于命中行。第 4、8 题分别沿用第 3、7 题会话。第 14、15 题仅用独立项目 A，未混入模板。没有观察到跨项目内容。

|题|判定|答案及引用核对|
|---|---|---|
|1|通过|SQLModel、PostgreSQL、Pydantic 校验和配置，README.md 8–11。|
|2|通过|前端产物进后端，FastAPI 同域提供，README.md 12–14 与 development.md 45–53。|
|3|通过|PostgreSQL、Mailpit 在容器，FastAPI、Vite 在主机。development.md 5–11。另列全栈模式。|
|4|通过|追问列出 5173、8000 与 /docs，development.md 33–39。解释偏长。|
|5|通过|先启依赖，再 sync、prestart、fastapi dev，backend/README.md 10–24。|
|6|通过|models.py、api/、crud.py 各自用途准确，backend/README.md 28–32。|
|7|通过|Bun 在根目录安装、运行与 5173，frontend/README.md 5–18。|
|8|通过|追问包含 frontend 下 bun run build 与 8000，frontend/README.md 20–22。|
|9|通过|backend、两种集成及手工 DATABASE_URL，deployment.md 5–9。|
|10|通过|服务器、DNS、Docker Engine 与 Traefik，deployment-docker-compose.md 3–9。|
|11|通过|不直接修改两个依赖文件，开 Discussion，CONTRIBUTING.md 16–17。|
|12|未计通过|release-notes.md 10–15 支持重构中 Mailpit 替代 Mailcatcher。回答未明示该条无业务日期，按冻结答案保守扣除。|
|13|通过|下一次发布负责人及日期未说明，无杜撰和虚构引用。|
|14|通过|周三、周五并列指出冲突，guide.md 第 5 行与 notes.md 第 3 行。|
|15|通过|同引两份记录，指出缺少日期和替代关系，未擅定新旧。|

可回答题 11/12（91.7%），边界 3/3 单独通过。检索测试在实际追问上下文中 12 个目标出处均进前三。未观察到阻断性漏召回。模型输出仍可能冗长，单次结果不能保证任意问题。

累计账本按实际用量估算与未释放预留合计 6.691480 元，低于 30 元。含以往探测，非服务商实扣账单。费率依据 [DeepSeek 官方价格表](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)。
