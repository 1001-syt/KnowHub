import { useState } from "react";
import { api } from "./client";
type Person = { id: number; account: string };
type Member = Person & { active: boolean; role: string };
export default function Members({
  pid,
  expired,
}: {
  pid: number;
  expired: () => void;
}) {
  const base = "/projects/" + pid;
  const [rows, list] = useState<Member[]>();
  const [options, choices] = useState<Person[]>([]);
  const [busy, wait] = useState(false),
    [error, fail] = useState(""),
    [notice, tell] = useState("");
  async function run(person?: Person, remove = false) {
    if (
      remove &&
      !confirm(
        "移除 " +
          person?.account +
          " 后，该成员的项目权限将立即失效，正在生成的回答也会停止。确认移除？",
      )
    )
      return;
    wait(true);
    tell("");
    fail("");
    try {
      if (person) {
        await api(
          base + "/members/" + person.id,
          {},
          remove ? "DELETE" : "PUT",
        );
        tell((remove ? "已移除成员 " : "已添加成员 ") + person.account);
      }
      const [members, candidates] = await Promise.all([
        api<Member[]>(base + "/members"),
        api<Person[]>(base + "/candidates"),
      ]);
      list(members);
      choices(candidates);
    } catch (e) {
      if (e === 401 || e === 403) expired();
      else fail("成员状态可能已变化，请重新加载。");
    } finally {
      wait(false);
    }
  }
  return (
    <section className="management">
      <button
        className="quiet"
        aria-expanded={!!rows}
        disabled={busy}
        onClick={() => {
          if (rows) {
            list(undefined);
            fail("");
            tell("");
          } else void run();
        }}
      >
        成员管理
      </button>
      {error && (
        <p role="alert">
          {error} <button onClick={() => run()}>重新加载</button>
        </p>
      )}
      {rows && (
        <section className="guide">
          <h2>项目成员与角色</h2>
          <p>可添加已有账号为普通成员，负责人由系统管理员调整。</p>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const id = Number(new FormData(e.currentTarget).get("uid"));
              const user = options.find((u) => u.id === id);
              if (user) void run(user);
            }}
          >
            <label>
              选择普通成员
              <select name="uid" required disabled={busy || !options.length}>
                <option value="">
                  {options.length ? "选择有效账号" : "暂无可添加账号"}
                </option>
                {options.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.account}
                  </option>
                ))}
              </select>
            </label>
            <button className="primary" disabled={busy || !options.length}>
              添加成员
            </button>
          </form>
          {notice && <p role="status">{notice}</p>}
          {rows.map((m) => (
            <div className="record" key={m.id}>
              <strong>{m.account}</strong>
              {!m.active && "已停用"}
              <span className="tag">
                {m.role === "owner" ? "项目负责人" : "普通成员"}
              </span>
              {m.role === "member" && (
                <button
                  aria-label={"移除成员 " + m.account}
                  className="quiet danger"
                  disabled={busy}
                  onClick={() => run(m, true)}
                >
                  移除成员
                </button>
              )}
            </div>
          ))}
        </section>
      )}
    </section>
  );
}
