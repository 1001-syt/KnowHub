import { useState } from "react";
import { api, serviceError } from "./client";

const categories = {
  paths_symbols: "路径与符号",
  documents: "文档",
  code: "源码片段",
  development: "研发记录",
};
type Category = keyof typeof categories;
type Policy = { version: number; allowed: Category[] };
type Entry = Policy & { actor_id: number; created_at: string };
const keys = Object.keys(categories) as Category[];

export default function ExternalPolicy({
  path,
  name,
  expired,
}: {
  path: string;
  name: string;
  expired: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [policy, setPolicy] = useState<Policy>();
  const [selected, setSelected] = useState<Category[]>([]);
  const [history, setHistory] = useState<Entry[]>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  function display(latest: Policy) {
    setPolicy(latest);
    setSelected(latest.allowed);
    setHistory(undefined);
  }

  async function run(action: () => Promise<void>) {
    setError("");
    setNotice("");
    setBusy(true);
    try {
      await action();
    } catch (e) {
      if (e === 401 || e === 403) return expired();
      setError(serviceError(e, "操作未完成，请重新读取授权后再试。"));
    } finally {
      setBusy(false);
    }
  }

  function load() {
    setOpen(true);
    setPolicy(undefined);
    void run(async () => display(await api<Policy>(path)));
  }

  function save() {
    if (!policy) return;
    void run(async () => {
      try {
        display(
          await api<Policy>(
            path,
            { version: policy.version, allowed: selected },
            "PUT",
          ),
        );
        setNotice("外发授权已保存。");
      } catch (e) {
        if (e !== 409) throw e;
        setPolicy(undefined);
        display(await api<Policy>(path));
        setError("授权版本冲突，已重新读取最新设置。请核对后再修改。");
      }
    });
  }

  const changed =
    policy &&
    keys.some((key) => selected.includes(key) !== policy.allowed.includes(key));
  return (
    <>
      <button
        className="quiet"
        aria-label={"模型外发 " + name}
        aria-expanded={open}
        disabled={busy}
        onClick={() => (open ? setOpen(false) : load())}
      >
        模型外发
      </button>
      {open && (
        <section
          className="sourcePolicy"
          aria-label={name + " 的模型外发"}
          aria-busy={busy}
        >
          <p>只记录允许发送给外部模型的内容类别。本阶段不会发送任何内容。</p>
          {busy && !policy && <p role="status">正在读取授权…</p>}
          {error && (
            <p role="alert">
              {error}{" "}
              <button onClick={load} disabled={busy}>
                重新读取
              </button>
            </p>
          )}
          {policy && (
            <>
              <fieldset disabled={busy}>
                <legend>允许外发的内容 · 当前版本 {policy.version}</legend>
                <div className="toolbar">
                  {keys.map((key) => (
                    <label key={key}>
                      <input
                        type="checkbox"
                        checked={selected.includes(key)}
                        onChange={(event) => {
                          setNotice("");
                          setError("");
                          setSelected(
                            event.target.checked
                              ? [...selected, key]
                              : selected.filter((value) => value !== key),
                          );
                        }}
                      />
                      {categories[key]}
                    </label>
                  ))}
                </div>
              </fieldset>
              <div className="toolbar">
                <button
                  className="primary"
                  onClick={save}
                  disabled={busy || !changed}
                >
                  保存外发授权
                </button>
                <button
                  className="quiet"
                  aria-expanded={!!history}
                  disabled={busy}
                  onClick={() =>
                    history
                      ? setHistory(undefined)
                      : void run(async () =>
                          setHistory(await api<Entry[]>(path + "/history")),
                        )
                  }
                >
                  变更记录
                </button>
              </div>
              {notice && <p role="status">{notice}</p>}
              {history?.length === 0 && <p>暂无变更记录。</p>}
              {history && (
                <ol>
                  {history.map((entry) => (
                    <li key={entry.version}>
                      版本 {entry.version} ·{" "}
                      {entry.allowed.map((key) => categories[key]).join("、") ||
                        "全部关闭"}
                      <p className="meta">
                        操作人 #{entry.actor_id} ·{" "}
                        <time dateTime={entry.created_at}>
                          {new Date(entry.created_at).toLocaleString("zh-CN")}
                        </time>
                      </p>
                    </li>
                  ))}
                </ol>
              )}
            </>
          )}
        </section>
      )}
    </>
  );
}
