import { useState, useEffect } from "react";
import { api } from "./client";
type Version = { path: string; key: string };
type Ref = Version & { first: number; last: number; text: string };
type Edge = {
  left: Ref;
  right: Ref;
  left_kind: string;
  right_kind: string;
  relation: string;
  id: number;
};
export default function Connections({
  base,
  owner,
  versions,
}: {
  base: string;
  owner: boolean;
  versions: Version[];
}) {
  const [rows, list] = useState<Edge[]>([]);
  const [focus, choose] = useState("");
  const [message, notice] = useState("");
  const [open, toggle] = useState(false);
  async function load() {
    try {
      list(await api<Edge[]>(base + "/connections"));
    } catch {
      list([]);
      notice("请重新核对权限。");
    }
  }
  useEffect(() => {
    if (!open) return;
    void load();
    const check = () => void load();
    window.addEventListener("focus", check);
    return () => window.removeEventListener("focus", check);
  }, [open, base]);
  return (
    <details onToggle={(e) => toggle(e.currentTarget.open)}>
      <summary>知识关联</summary>
      {owner && (
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            const d = new FormData(e.currentTarget);
            const span = (k: string) => ({
              key: d.get(k),
              first: Number(d.get(k + "First")),
              last: Number(d.get(k + "Last")),
            });
            try {
              await api(base + "/connections", {
                left: span("left"),
                right: span("right"),
                left_kind: d.get("leftRole"),
                right_kind: d.get("rightRole"),
                relation: d.get("relation"),
              });
              choose("");
              notice("已连接两个版本。");
              await load();
            } catch {
              notice("请核对来源权限、类型和原文行段。");
            }
          }}
        >
          {["left", "right"].map((k, i) => (
            <fieldset key={k}>
              <legend>{i ? "终点" : "起点"}</legend>
              <label>
                对象类型
                <select name={k + "Role"}>
                  {["需求", "设计", "源码", "决策", "故障", "解决方案"].map(
                    (x) => (
                      <option key={x}>{x}</option>
                    ),
                  )}
                </select>
              </label>
              <label>
                依据版本
                <select required name={k}>
                  {versions.map((v) => (
                    <option key={v.key} value={v.key}>
                      {v.path} · {v.key}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                首行
                <input
                  type="number"
                  name={k + "First"}
                  min={1}
                  defaultValue={1}
                  required
                />
              </label>
              <label>
                末行
                <input
                  type="number"
                  name={k + "Last"}
                  min={1}
                  defaultValue={1}
                  required
                />
              </label>
            </fieldset>
          ))}
          <label>
            关系
            <select name="relation">
              {["设计依据", "实现", "涉及", "解决", "采纳", "依赖"].map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
          </label>
          <button>保存关联</button>
        </form>
      )}
      <p>{message}</p>
      {focus && <button onClick={() => choose("")}>全部可见关联</button>}
      {rows
        .filter((r) => !focus || [r.left.key, r.right.key].includes(focus))
        .map((r) => (
          <article key={r.id}>
            <strong>
              {r.left_kind} → {r.relation} → {r.right_kind}
            </strong>
            {[r.left, r.right].map((v, i) => (
              <div key={i}>
                <button onClick={() => choose(v.key)}>
                  {v.path} · {v.key} · {v.first}–{v.last}
                </button>
                <pre>{v.text}</pre>
              </div>
            ))}
          </article>
        ))}
    </details>
  );
}
