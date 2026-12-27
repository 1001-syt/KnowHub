import { useState, type FormEvent } from "react";
import { ChevronDownIcon, ChevronRightIcon } from "@radix-ui/react-icons";
import { api, serviceError } from "./client";
import Repository from "./repository";
import ExternalPolicy from "./external-policy";

const kinds = {
  directory: "本地目录",
  zip: "ZIP 压缩包",
  github: "GitHub",
  gitlab: "GitLab",
};
type Member = { id: number; account: string; active: boolean; role: string };
type Access = { sourceId: number; members: Member[]; readers: number[] };
type Source = {
  id: number;
  name: string;
  kind: keyof typeof kinds;
  enabled: boolean;
};

export default function SourceManagement({
  pid,
  expired,
}: {
  pid: number;
  expired: () => void;
}) {
  const base = "/projects/" + pid + "/sources";
  const [rows, setRows] = useState<Source[]>();
  const [access, setAccess] = useState<Access>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
    } catch (e) {
      if (e === 401 || e === 403) expired();
      else
        setError(
          serviceError(
            e,
            e === 422
              ? "请检查来源名称和类型。"
              : "操作未完成，请重新加载来源。",
          ),
        );
    } finally {
      setBusy(false);
    }
  }

  const load = () =>
    run(async () => {
      setAccess(undefined);
      setRows(await api<Source[]>(base));
    });

  function editReaders(
    source: Source,
    change?: { person: Member; revoke: boolean },
  ) {
    if (!change && access?.sourceId === source.id) {
      setAccess(undefined);
      return;
    }
    void run(async () => {
      const path = base + "/" + source.id + "/readers";
      if (change) {
        const { person, revoke } = change;
        await api(path + "/" + person.id, {}, revoke ? "DELETE" : "PUT");
        setNotice(
          source.name +
            (revoke ? " 已撤销读取权限 · " : " 已授予读取权限 · ") +
            person.account,
        );
      } else {
        setAccess(undefined);
      }
      const [people, readers] = await Promise.all([
        api<Member[]>("/projects/" + pid + "/members"),
        api<number[]>(path),
      ]);
      setAccess({
        sourceId: source.id,
        members: people.filter((person) => person.role === "member"),
        readers,
      });
    });
  }

  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    const name = String(fields.get("name")).trim();
    if (!name) {
      setError("请输入来源名称。");
      setNotice("");
      return;
    }
    void run(async () => {
      const source = await api<Source>(base, {
        name,
        kind: fields.get("kind"),
      });
      setRows([...rows!, source]);
      form.reset();
      setNotice("已添加来源 " + source.name);
    });
  }

  function toggle(source: Source) {
    void run(async () => {
      const updated = await api<Source>(
        base + "/" + source.id,
        { enabled: !source.enabled },
        "PATCH",
      );
      setRows(rows!.map((item) => (item.id === source.id ? updated : item)));
      setNotice((updated.enabled ? "已启用 " : "已停用 ") + updated.name);
    });
  }

  return (
    <section className="management">
      <button
        className="quiet"
        aria-expanded={!!rows}
        disabled={busy}
        onClick={() => {
          if (!rows) return void load();
          setRows(undefined);
          setAccess(undefined);
          setNotice("");
          setError("");
        }}
      >
        {rows ? <ChevronDownIcon /> : <ChevronRightIcon />}
        源码来源
      </button>
      {error && (
        <p role="alert">
          {error}{" "}
          <button disabled={busy} onClick={load}>
            重新加载
          </button>
        </p>
      )}
      {busy && !rows && <p role="status">正在读取来源…</p>}
      {rows && (
        <section className="guide" aria-label="源码来源管理" aria-busy={busy}>
          <h2>源码来源管理</h2>
          <p>为每个来源取一个便于辨认的名称。登记时不会上传文件或连接仓库。</p>
          <form onSubmit={create}>
            <label>
              来源名称
              <input
                name="name"
                maxLength={128}
                placeholder="例如，订单服务"
                required
                disabled={busy}
              />
            </label>
            <label>
              来源类型
              <select name="kind" disabled={busy}>
                {Object.entries(kinds).map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <button className="primary" disabled={busy}>
              添加来源
            </button>
          </form>
          {notice && <p role="status">{notice}</p>}
          {!rows.length && <p>本项目还没有源码来源。</p>}
          <ul>
            {rows.map((source) => (
              <li key={source.id} className="record">
                <strong>{source.name}</strong>
                <small>
                  #{source.id} · {kinds[source.kind]}
                </small>
                <span className={source.enabled ? "tag" : undefined}>
                  {source.enabled ? "已启用" : "已停用"}
                </span>
                <button
                  className={source.enabled ? "quiet danger" : "quiet"}
                  aria-label={
                    (source.enabled ? "停用 " : "启用 ") + source.name
                  }
                  disabled={busy}
                  onClick={() => toggle(source)}
                >
                  {source.enabled ? "停用" : "启用"}
                </button>
                <button
                  className="quiet"
                  aria-label={"可读成员 " + source.name}
                  aria-expanded={access?.sourceId === source.id}
                  disabled={busy}
                  onClick={() => editReaders(source)}
                >
                  可读成员
                </button>
                {source.enabled &&
                  (source.kind === "github" || source.kind === "gitlab") && (
                    <Repository
                      kind={source.kind}
                      path={base + "/" + source.id + "/repository"}
                    />
                  )}
                <ExternalPolicy
                  path={base + "/" + source.id + "/external-policy"}
                  name={source.name}
                  expired={expired}
                />
                {access?.sourceId === source.id && (
                  <section
                    className="w-full"
                    aria-label={source.name + " 的可读成员"}
                  >
                    <p>来源启用后，项目负责人默认可读。普通成员需单独授权。</p>
                    {!source.enabled && <p>来源已停用，所有人暂时无法读取。</p>}
                    {!access.members.length && <p>当前项目还没有普通成员。</p>}
                    {access.members.map((person) => {
                      const granted = access.readers.includes(person.id);
                      return (
                        <div className="record" key={person.id}>
                          <strong>{person.account}</strong>
                          {!person.active && <span>账号已停用</span>}
                          <span>{granted ? "已授权" : "未授权"}</span>
                          <button
                            className={granted ? "quiet danger" : "quiet"}
                            aria-label={
                              granted
                                ? "撤销 " + person.account + " 的读取权限"
                                : "允许 " + person.account + " 读取"
                            }
                            disabled={busy || (!granted && !person.active)}
                            onClick={() =>
                              editReaders(source, { person, revoke: granted })
                            }
                          >
                            {granted ? "撤销授权" : "允许读取"}
                          </button>
                        </div>
                      );
                    })}
                  </section>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
    </section>
  );
}
