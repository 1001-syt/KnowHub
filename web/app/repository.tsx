import { useState, type FormEvent } from "react";
import { api } from "./client";
import { Capabilities, type FileCapabilities } from "./capabilities";
import { fileLabels } from "./project-files";
type Preview = {
  id: string;
  token: string;
  sha: string;
  development?: { count: number; excluded: number };
  missing: string[];
  items: {
    category: string;
    capabilities: FileCapabilities;
    path: string;
    change: string;
    reason: string | null;
  }[];
};
const statuses: Record<string, string> = {
  ready: "可同步",
  queued: "等待同步",
  sent: "已排队",
  fetching: "正在读取",
  preview: "等待确认",
  importing: "正在导入",
  paused: "已暂停",
  failed: "同步失败，请检查连接后重试",
  retry: "网络异常，等待重试",
  limited: "平台限流，等待重试",
  denied: "读取授权失效",
  identity: "仓库标识变更",
  branch: "分支不可用",
  incomplete: "清单不完整",
};
const labels: Record<string, string> = {
  new: "新增",
  modified: "修改",
  unchanged: "未变",
  excluded: "已排除",
  symlink: "链接",
  submodule: "子模块",
  lfs: "大文件指针",
};
type Settings = {
  repository: string;
  scope: string;
  since?: string;
  until?: string;
  branch: string;
  credential: boolean;
  status: string;
  minutes: number;
  next_at: string | null;
  success_at: string | null;
  preview?: Preview;
};
export default function Repository({
  path,
  kind,
}: {
  path: string;
  kind: "github" | "gitlab";
}) {
  const [current, show] = useState<Settings | null>();
  const [busy, setBusy] = useState(false);
  const [error, fail] = useState("");
  const address =
    kind === "github" ? "https://api.github.com" : "https://gitlab.com/api/v4";
  const reload = async () => show(await api<Settings | null>(path));
  async function run(action: () => Promise<void>) {
    setBusy(true);
    fail("");
    try {
      await action();
    } catch (e) {
      fail(
        e === 409
          ? "范围、凭据或预览已变化，请刷新状态后重试。"
          : "请求失败，请检查平台许可、仓库路径、网络与只读令牌。",
      );
    } finally {
      setBusy(false);
    }
  }
  function change(action: string, data: object = {}, method = "POST") {
    void run(async () => {
      await api(path + "/" + action, data, method);
      await reload();
    });
  }
  function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const data = Object.fromEntries(new FormData(form));
    if (!data.since && !data.until) {
      delete data.since;
      delete data.until;
    }
    (form.elements.namedItem("token") as HTMLInputElement).value = "";
    void run(async () =>
      show(await api<Settings>(path, { ...data, address }, "PUT")),
    );
  }
  const preview = current?.preview;
  return (
    <>
      <button
        disabled={busy}
        className="quiet"
        aria-expanded={current !== undefined}
        onClick={() =>
          current !== undefined ? show(undefined) : void run(reload)
        }
      >
        连接仓库
      </button>
      {error && <p role="alert">{error}</p>}
      {current !== undefined && (
        <section className="w-full break-all">
          <p>{address} · 仅只读访问</p>
          {current && (
            <>
              <p role="status">
                已连接 · {current.repository} ·{" "}
                {current.credential ? "已配置凭据" : "匿名访问"} ·{" "}
                {statuses[current.status]}
              </p>
              <small>
                最近成功（UTC）{current.success_at || "暂无"}{" "}
                {current.next_at && " · 下次检查（UTC）" + current.next_at}
              </small>
              <div className="record">
                <button
                  disabled={busy}
                  className="quiet danger"
                  onClick={() => {
                    if (
                      window.confirm(
                        "断开后将清除凭据并停止该来源的同步与读取。确认断开？",
                      )
                    )
                      void run(async () => {
                        await api(path, {}, "DELETE");
                        show(null);
                      });
                  }}
                >
                  断开连接
                </button>
                <button disabled={busy} onClick={() => change("sync")}>
                  {current.status === "paused" ? "恢复并同步" : "立即同步"}
                </button>
                <button disabled={busy} onClick={() => change("pause")}>
                  暂停同步
                </button>
                <button disabled={busy} onClick={() => void run(reload)}>
                  刷新状态
                </button>
              </div>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  change(
                    "schedule",
                    {
                      minutes: Number(
                        new FormData(e.currentTarget).get("minutes"),
                      ),
                    },
                    "PUT",
                  );
                }}
              >
                <label>
                  同步间隔（分钟，0 关闭）
                  <input
                    type="number"
                    min="0"
                    max="10080"
                    name="minutes"
                    required
                    defaultValue={current.minutes}
                  />
                </label>
                <button disabled={busy}>保存定时</button>
              </form>
              {preview && (
                <form
                  key={preview.id}
                  onSubmit={(e) => {
                    e.preventDefault();
                    change("confirm", {
                      id: preview.id,
                      token: preview.token,
                      mirror: true,
                    });
                  }}
                >
                  <p>
                    固定提交 {preview.sha} · {preview.items.length} 项 · 移除{" "}
                    {preview.missing.length} 项
                  </p>
                  {preview.development && (
                    <p>
                      研发记录 {preview.development.count} 条 · 已排除{" "}
                      {preview.development.excluded} 条
                    </p>
                  )}
                  <details>
                    <summary>核对文件变化</summary>
                    {preview.items.map((i) => (
                      <p key={i.path}>
                        {i.path} · {fileLabels[i.category]} ·{" "}
                        <Capabilities value={i.capabilities} /> ·{" "}
                        {labels[i.change]}{" "}
                        {i.reason && (labels[i.reason] || i.reason)}
                      </p>
                    ))}
                    {preview.missing.map((p) => (
                      <p key={"remove/" + p}>移除 · {p}</p>
                    ))}
                  </details>
                  <label>
                    <input type="checkbox" required />
                    确认本次替换，并允许同范围完整同步自动移除消失或不再符合筛选条件的文件
                  </label>
                  <button disabled={busy}>确认镜像同步</button>
                </form>
              )}
            </>
          )}
          <form onSubmit={save} autoComplete="off">
            <label>
              仓库路径
              <input
                name="repository"
                required
                placeholder="组织/项目"
                defaultValue={current?.repository}
              />
            </label>
            <label>
              目标分支
              <input
                name="branch"
                placeholder="默认分支"
                defaultValue={current?.branch}
              />
            </label>
            <label>
              目录范围
              <input
                name="scope"
                placeholder="留空同步整个仓库"
                defaultValue={current?.scope}
              />
            </label>
            <fieldset>
              <legend>研发记录（UTC，起止日期均包含，留空关闭）</legend>
              <small>
                限定目录时只取相关提交。整仓还包括问题及合入目标分支的请求。提交和合并不代表上线。
              </small>
              <label>
                开始日期
                <input
                  type="date"
                  name="since"
                  defaultValue={current?.since || ""}
                />
              </label>
              <label>
                结束日期
                <input
                  type="date"
                  name="until"
                  defaultValue={current?.until || ""}
                />
              </label>
            </fieldset>
            <label>
              只读令牌
              <input
                type="password"
                autoComplete="new-password"
                name="token"
                placeholder="留空改为匿名访问"
              />
            </label>
            <button disabled={busy}>验证并保存</button>
          </form>
        </section>
      )}
    </>
  );
}

export function RepositoryAccess({ pid }: { pid: number }) {
  const [rows, show] = useState<{ id: number; name: string; kind: string }[]>();
  const [notice, set] = useState("");
  const base = "/projects/" + pid + "/sources";
  async function verify(sid: number, form?: HTMLFormElement) {
    const path = base + "/" + sid + "/repository/access";
    set("");
    try {
      if (form) {
        const token = new FormData(form).get("token");
        form.reset();
        await api(path, { token }, "PUT");
      }
      const state = await api<{ access: string }>(path);
      set(
        state.access === "verified"
          ? "已核验读取资格，请刷新项目。"
          : state.access === "unavailable"
            ? "平台暂不可用，已暂停读取。"
            : "无法确认仓库权限，已暂停读取。",
      );
    } catch {
      set("核验失败，请检查权限和只读令牌。");
    }
  }
  return (
    <section className="management">
      <button
        className="quiet"
        onClick={() => {
          set("");
          if (rows) show(undefined);
          else
            void api<{ id: number; name: string; kind: string }[]>(
              base + "/repositories/mine",
            )
              .then(show)
              .catch(() => set("无法读取授权列表。"));
        }}
      >
        我的仓库权限
      </button>
      {rows && (
        <section className="guide">
          <p>
            {rows.length
              ? "公开仓库可匿名核验，私有仓库请提供个人只读令牌。留空保存会移除个人令牌。"
              : "没有需要单独核验的仓库。"}
          </p>
          {rows.map((row) => (
            <form
              key={row.id}
              autoComplete="off"
              onSubmit={(e) => {
                e.preventDefault();
                void verify(row.id, e.currentTarget);
              }}
            >
              <label>
                {row.kind} · {row.name}
                <input
                  type="password"
                  name="token"
                  autoComplete="new-password"
                  placeholder="个人只读令牌"
                />
              </label>
              <button>保存个人授权</button>
              <button type="button" onClick={() => void verify(row.id)}>
                核验读取资格
              </button>
            </form>
          ))}
        </section>
      )}
      {notice && <p role="status">{notice}</p>}
    </section>
  );
}
