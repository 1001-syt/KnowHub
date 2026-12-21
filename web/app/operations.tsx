import { useEffect, useState } from "react";
import { api } from "./client";
type Event = {
  id: number;
  actor: string;
  action: string;
  project: number | null;
  target: number;
  result: string;
  time: string;
};
type Failure = {
  id: string;
  project: number;
  kind: string;
  time: string;
  reason: string;
  attempts: number | null;
};
type Report = { model: number | null; events: Event[]; failures: Failure[] };
const kinds: Record<string, string> = {
  answer: "问答",
  overview: "导览",
  import: "导入",
  item: "导入项",
};
const actions: Record<string, string> = {
  "user.create": "创建账号",
  "user.disable": "停用账号",
  "user.reset": "重置密码",
  "project.create": "创建项目并指定负责人",
  "project.update": "修改项目",
  "owner.assign": "指定负责人",
  "owner.remove": "移除负责人",
  "member.add": "添加成员",
  "member.remove": "移除成员",
  "documents.import": "提交导入",
  "documents.retry": "重试导入",
  "document.publish": "发布版本",
  "document.delete": "删除文档",
  "document.failed": "处理导入项",
  "model.create": "保存模型",
  "model.test": "测试模型",
  "model.enable": "启用模型",
};
const date = (s: string) =>
  new Date(s).toLocaleString("zh-CN", { hour12: false });
export default function Operations() {
  const [report, show] = useState<Report>();
  const [busy, wait] = useState(false);
  const [error, fail] = useState(false);
  async function load() {
    wait(true);
    fail(false);
    try {
      show(await api<Report>("/admin/operations"));
    } catch {
      show(undefined);
      fail(true);
    } finally {
      wait(false);
    }
  }
  useEffect(() => {
    void load();
  }, []);
  return (
    <section className="guide operations">
      <div className="toolbar">
        <h2>运行状态</h2>
        <button className="quiet" disabled={busy} onClick={load}>
          刷新状态
        </button>
      </div>
      {error && <p role="alert">状态读取失败，请刷新重试。</p>}
      {report && (
        <>
          <p>
            {report.model
              ? "模型配置 v" + report.model + " 已通过测试并已启用"
              : "暂无已验证并启用的模型"}{" "}
            · 失败任务与失败导入项各显示最近 50 条
          </p>
          {!report.failures.length && <p>暂无失败记录</p>}
          {report.failures.map((f) => (
            <div className="record" key={f.kind + f.id}>
              <span className="tag">{kinds[f.kind]}</span>
              <strong>{f.reason}</strong>
              <small>
                {date(f.time)} · 项目 #{f.project} ·{" "}
                {f.attempts !== null
                  ? "尝试 " + f.attempts + " 次 · 任务"
                  : "导入项"}{" "}
                #{f.id}
              </small>
            </div>
          ))}
          <h2>最近 100 条审计记录</h2>
          {!report.events.length && <p>暂无操作记录</p>}
          {report.events.map((e) => (
            <div key={e.id} className="record">
              <small>{date(e.time)}</small>
              <strong>
                {e.actor} · {actions[e.action] || e.action}
              </strong>
              <span>
                {e.project && "项目 #" + e.project + " · "}目标 #{e.target}
              </span>
              <span className="tag">
                {["success", "ok"].includes(e.result) ? "成功" : e.result}
              </span>
            </div>
          ))}
        </>
      )}
    </section>
  );
}
