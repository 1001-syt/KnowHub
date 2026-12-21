import { useState } from "react";
import { api } from "./client";
type Model = {
  version: number;
  provider: string;
  address: string;
  model: string;
  key: string;
  verified: boolean;
  enabled: boolean;
};
export default function Models() {
  const [rows, setRows] = useState<Model[] | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  async function run(path = "", data?: object) {
    setBusy(true);
    setError("");
    try {
      if (data) await api("/admin/models" + path, data);
      setRows(await api<Model[]>("/admin/models"));
    } catch (e) {
      setRows(null);
      setError(
        e === 403
          ? "无管理权限"
          : e === 422
            ? "请检查服务地址、模型名称和密钥格式。"
            : "操作失败，请检查密钥、模型服务和预算后重试。",
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <section>
      <button
        className="quiet"
        disabled={busy}
        onClick={() => (rows ? setRows(null) : run())}
      >
        模型配置
      </button>
      {error && <p role="alert">{error}</p>}
      {rows && (
        <>
          <p>
            问答会向 DeepSeek
            发送问题、必要的追问上下文与本项目相关原文。导览会处理全部有效文档的要点及必要原文。测试连接使用模拟资料。
          </p>
          <form
            autoComplete="off"
            onSubmit={(e) => {
              e.preventDefault();
              const data = Object.fromEntries(new FormData(e.currentTarget));
              e.currentTarget.reset();
              void run("", data);
            }}
          >
            <label>
              服务商
              <input name="provider" required defaultValue="deepseek" />
            </label>
            <label>
              服务地址
              <input
                name="address"
                required
                defaultValue="https://api.deepseek.com"
              />
            </label>
            <label>
              模型标识
              <input name="model" required defaultValue="deepseek-flash" />
            </label>
            <label>
              API 密钥
              <input required name="key" autoComplete="off" type="password" />
            </label>
            <button className="primary" disabled={busy}>
              保存新版本
            </button>
          </form>
          {rows.map((m) => (
            <article key={m.version}>
              <p>
                版本 {m.version} · {m.provider} · {m.model} · {m.address} ·{" "}
                {m.key}
              </p>
              <button
                className="quiet"
                disabled={busy}
                onClick={() => run("/" + m.version + "/test", {})}
              >
                测试连接
              </button>
              <button
                className="primary"
                disabled={busy || !m.verified || m.enabled}
                onClick={() => run("/" + m.version + "/enable", {})}
              >
                {m.enabled ? "已启用" : "启用"}
              </button>{" "}
              {m.verified ? "测试通过" : "待测试"}
            </article>
          ))}
        </>
      )}
    </section>
  );
}
