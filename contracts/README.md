# Python 与 pi 内部消息 v1

每条消息是一个 UTF-8 JSON 对象，最大 65536 字节，含空白。每条均带字符串 version、run_id 和 attempt_id。kind 区分运行、尝试、证据、只读工具、事件、错误、取消。不接受未知字段或工具参数中的项目覆盖。sequence 使用正安全整数。错误仅传固定分类及是否可重试，不传内部异常内容。

protocol.schema.json 由 backend/app/protocol.py 的 WIRE.json_schema() 导出。修改时同步 agent-runtime/src/protocol.ts 和 cases.json，并运行两端校验。结构合法后仍须执行服务认证、授权、快照与尝试检查，这些由后续步骤实现。本步没有开放业务调用接口。
