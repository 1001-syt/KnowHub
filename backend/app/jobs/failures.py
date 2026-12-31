TRANSIENT = {"timeout", "network", "rate", "service"}
MESSAGES = {
    "knowledge_changed": "项目知识状态已变化，请重新提问。",
    "parser_failure": "源码解析失败，请检查解析环境和文件后重试。",
    "invalid_snapshot": "项目清单或原件已变化，请重新预览。",
    "auth": "模型密钥无效，请联系管理员。",
    "service_auth": "内部服务认证失败，请联系管理员。",
    "rate": "模型请求过多，请稍后重试。",
    "network": "无法连接模型服务，请稍后重试。",
    "timeout": "模型响应超时，请稍后重试。",
    "parse": "模型响应格式异常，请重试。",
    "budget": "模型预算不足，请联系管理员。",
    "balance": "模型账户余额不足，请联系管理员。",
    "invalid_citations": "未能核实引用，请重新提问。",
    "requested": "已停止生成。",
    "revision_changed": "资料已更新，请重新提问。",
    "access_changed": "访问权限已变化。",
    "context": "上下文过长，请缩小问题范围。",
    "tool_limit": "已达到工具调用上限，请缩小范围。",
    "lease_expired": "执行连接中断，请重试。",
    "hard_timeout": "任务已超时，请重试。",
    "empty": "暂无有效资料。",
    "configuration": "请联系管理员测试并启用模型。",
}


def message(reason):
    return MESSAGES.get(reason, "服务暂时不可用，请稍后重试。")


class Failure(Exception):
    def __init__(self, code):
        self.code = code if code in MESSAGES or code in {"service", "lease_expired"} else "service"
        super().__init__(self.code)
