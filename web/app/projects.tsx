import { useState, useEffect } from "react";
import { api } from "./client";
import type { Account } from "./accounts";
type Project = {
  id: number;
  name: string;
  description: string;
  owners: number[];
};
export default function Projects({ sync }: { sync: () => Promise<void> }) {
  const [people, users] = useState<Account[]>([]),
    [rows, list] = useState<Project[]>([]);
  const [target, edit] = useState<Project>();
  const [busy, wait] = useState(false),
    [error, fail] = useState(""),
    [notice, tell] = useState("");
  async function run(path = "", method = "GET", body?: object, msg = "") {
    wait(true);
    tell("");
    fail("");
    try {
      if (body) {
        await api("/admin/projects" + path, body, method);
        tell(msg);
        edit(undefined);
        await sync();
      }
      const [a, b] = await Promise.all([
        api<Account[]>("/admin/users"),
        api<Project[]>("/admin/projects"),
      ]);
      users(a);
      list(b);
    } catch (e) {
      fail(
        e === 409
          ? "请至少保留一名有效负责人，先指定继任人。"
          : "项目操作失败，请检查输入与账号状态并刷新。",
      );
    } finally {
      wait(false);
    }
  }
  useEffect(() => {
    void run();
  }, []);
  function options(exclude: number[] = []) {
    return (
      <>
        <option value="">选择有效账号</option>
        {people
          .filter((u) => u.active && !exclude.includes(u.id))
          .map((u) => (
            <option key={u.id} value={u.id}>
              {u.account}
            </option>
          ))}
      </>
    );
  }
  return (
    <section className="guide">
      <h2>管理项目与负责人</h2>
      <p>管理员可维护项目信息。只有明确加入项目后才能阅读资料与导览。</p>
      <form
        key={target?.id || 0}
        onSubmit={(e) => {
          e.preventDefault();
          const form = e.currentTarget;
          const data = Object.fromEntries(new FormData(form));
          form.reset();
          void run(
            target ? "/" + target.id : "",
            target ? "PATCH" : "POST",
            data,
            target ? "项目信息已保存" : "项目已创建",
          );
        }}
      >
        <label>
          项目名称
          <input
            name="name"
            required
            maxLength={128}
            defaultValue={target?.name}
          />
        </label>
        <label>
          项目简介
          <input
            name="description"
            maxLength={1000}
            defaultValue={target?.description}
          />
        </label>
        {!target && (
          <label>
            首位负责人
            <select name="owner_id" required>
              {options()}
            </select>
          </label>
        )}
        <button className="primary" disabled={busy}>
          {target ? "保存修改" : "创建项目"}
        </button>
        {target && (
          <button
            type="button"
            className="quiet"
            onClick={() => edit(undefined)}
          >
            取消
          </button>
        )}
      </form>
      {notice && <p role="status">{notice}</p>}
      {error && <p role="alert">{error}</p>}
      {rows.map((p) => (
        <section key={p.id} className="projectAdmin">
          <div className="record">
            <strong>{p.name}</strong>
            <button
              className="quiet"
              disabled={busy}
              onClick={() => {
                edit(p);
                document
                  .querySelector(".projectAdmin")
                  ?.parentElement?.scrollIntoView();
              }}
            >
              编辑项目
            </button>
          </div>
          <p>{p.description}</p>
          <div className="toolbar">
            负责人
            {people
              .filter((u) => p.owners.includes(u.id))
              .map((u) => (
                <button
                  key={u.id}
                  disabled={busy}
                  className="quiet danger"
                  onClick={() => {
                    if (
                      confirm(
                        "移除 " +
                          u.account +
                          " 的负责人身份将同时撤销项目访问权限，确认移除？",
                      )
                    )
                      void run(
                        "/" + p.id + "/owners/" + u.id,
                        "DELETE",
                        {},
                        "已移除负责人",
                      );
                  }}
                >
                  移除 {u.account}
                  {!u.active && "（停用）"}
                </button>
              ))}
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const form = e.currentTarget;
              const id = new FormData(form).get("uid");
              form.reset();
              void run("/" + p.id + "/owners/" + id, "PUT", {}, "负责人已指定");
            }}
          >
            <label>
              新增负责人
              <select name="uid" required>
                {options(p.owners)}
              </select>
            </label>
            <button className="quiet" disabled={busy}>
              指定负责人
            </button>
          </form>
        </section>
      ))}
    </section>
  );
}
