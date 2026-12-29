# Python 与 pi 内部消息 v1

每条消息是一个 UTF-8 JSON 对象，最大 65536 字节，含空白。每条均带字符串 version、run_id 和 attempt_id。kind 区分运行、尝试、证据、只读工具、源码结果、事件、错误、取消。不接受未知字段或工具参数中的项目覆盖。sequence 使用正安全整数。错误仅传固定分类及是否可重试，不传内部异常内容。

protocol.schema.json 由 backend/app/protocol.py 的 WIRE.json_schema() 导出。修改时同步 agent-runtime/src/protocol.ts 和 cases.json，并运行两端校验。结构合法后，Worker 仍须执行服务认证、授权、快照与尝试检查。

## 源码操作

- browse_directory 使用相对目录筛选，根目录为空字符串。目录行仅返回逻辑路径。
- find_definition 查找精确符号。位置带本轮随机 locator 和闭区间行号，允许定位长函数。没有正文的位置不提供引用编号。
- search_source 检索当前可见发布集，read_lines 仅按已发放的 locator 和起止行补读。片段行必须同时带 text 和 id，最多 60 行及 16 KiB。
- source_result 按 run_id、attempt_id 和 request_id 关联。模型只接收本轮证据短编号，真实绑定留在 Python。每次源码模型请求等待 Worker 复核授权。旧文档工具沿用原响应格式。

- query_development 在本轮可见的已发布快照中过滤 kind、state、source_id 与 UTC 日界。0 表示所有可见来源，空日期表示不限制。返回的正文仅作证据，id 只对本轮有效。记录最多 8 条，单条展示最多 3500 字符，单次结果 16000 字节，沿用本轮总预算。

- 文本源码的搜索及补读位置携带可选的 basis=text，仅表示词法匹配。精确定义和静态关系分别由 find_definition 与 query_relations 核验。
