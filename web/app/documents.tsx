import { useState, useEffect, useRef, type ChangeEvent } from "react";
import { serviceError } from "./client";
import ProjectImport from "./project-import";
import dynamic from "next/dynamic";
import {
  ReaderIcon,
  UploadIcon,
  FileTextIcon,
  TrashIcon,
} from "@radix-ui/react-icons";
const Reader = dynamic(() => import("./markdown"));
type Doc = {
  id: number;
  path: string;
  name: string;
  version: number;
  replace_path?: string;
  published_at: string;
};
type Row = {
  path: string;
  error?: string;
  state: string;
  action: string;
  size: number;
  retryable: boolean;
};
type Batch = { id: number; items: Row[]; state: string };
type Preview = {
  items: Row[];
  token: string;
  retained: string[];
  error?: string;
};
const labels: Record<string, string> = {
  new: "新增",
  replace: "替换",
  unchanged: "内容未变",
  invalid: "不支持",
  pending: "待处理",
  parsing: "解析中",
  indexing: "索引中",
  published: "已生效",
  failed: "失败",
  extension: "仅支持 .md 文件",
  encoding: "请转为 UTF-8 编码",
  size: "文件过大，请拆分",
  count: "文件过多，请分批上传",
  total: "批次过大，请分批上传",
  parse: "请检查文件是否为空或含有二进制内容",
  storage: "原件读取失败，请重新上传",
  access: "请检查负责人权限",
  index: "索引失败，请重试",
};
function Results({ items }: { items: Row[] }) {
  return (
    <ul className="results">
      {items.map((r) => (
        <li key={r.path}>
          <span>{r.path}</span>
          {r.size != null && <small>{r.size.toLocaleString()} B</small>}
          <strong className={r.error ? "issue" : ""}>
            {labels[r.action || r.state]}
          </strong>
          {r.error && <small className="issue">{labels[r.error]}</small>}
        </li>
      ))}
    </ul>
  );
}
export default function Documents({
  revision,
  pid,
  owner,
  expired,
}: {
  revision?: number;
  pid: number;
  owner: boolean;
  expired: () => void;
}) {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [doc, setDoc] = useState<Doc & { text: string }>();
  const [preview, setPreview] = useState<Preview>();
  const [batch, setBatch] = useState<Batch>();
  const [recent, setRecent] = useState<number[]>([]);
  const [filter, setFilter] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const payload = useRef<FormData | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const active = useRef(0);
  async function request<T>(
    path: string,
    method = "GET",
    body?: FormData,
  ): Promise<T> {
    const headers = new Headers();
    if (method !== "GET") {
      const token = await fetch("/api/auth/csrf", { cache: "no-store" });
      if (!token.ok) throw token.status;
      headers.set("X-CSRF-Token", (await token.json()).csrf);
    }
    const r = await fetch("/api/projects/" + pid + "/" + path, {
      method,
      headers,
      body,
      cache: "no-store",
    });
    if (!r.ok) throw r.status;
    return r.status === 204 ? (undefined as T) : r.json();
  }
  function fail(e: unknown) {
    if (e === 401 || e === 403) {
      setDoc(undefined);
      setDocs([]);
      expired();
      return;
    }
    setError(
      e === 409
        ? "资料或任务状态已变化，请刷新后重新确认。"
        : e === 413 || e === 400
          ? "批次过大或文件过多，请分批上传。"
          : e === 422
            ? "请检查相对路径，移除重名或不合法的文件。"
            : serviceError(e, "请求未完成，请刷新重试。"),
    );
  }
  async function act(fn: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await fn();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  }
  const lastDirectory = useRef(0);
  useEffect(() => {
    if (revision !== undefined) void directory().catch(fail);
  }, [revision]);
  async function directory() {
    const requestId = ++lastDirectory.current;
    const list = await request<Doc[]>("documents");
    if (requestId !== lastDirectory.current) return;
    setDocs(list);
    setDoc((current) =>
      current &&
      list.some((d) => d.id === current.id && d.version === current.version)
        ? current
        : undefined,
    );
  }
  async function track(id: number, generation = ++active.current) {
    clearTimeout(timer.current);
    const next = await request<Batch>("imports/" + id);
    if (active.current !== generation) return;
    setBatch(next);
    if (["queued", "running"].includes(next.state)) {
      timer.current = setTimeout(
        () => void track(id, generation).catch(fail),
        750,
      );
    } else await directory();
  }
  useEffect(() => {
    let live = true;
    void act(async () => {
      await directory();
      if (owner) {
        const ids = await request<number[]>("imports");
        if (!live) return;
        setRecent(ids);
        if (ids.length) await track(ids[0]);
      }
    });
    return () => {
      lastDirectory.current++;
      live = false;
      active.current++;
      clearTimeout(timer.current);
    };
  }, [pid, owner]);
  function choose(e: ChangeEvent<HTMLInputElement>, target?: string) {
    const files = Array.from(e.target.files || []);
    e.target.value = "";
    if (!files.length) return;
    const data = new FormData();
    const root = files[0].webkitRelativePath?.split("/")[0];
    if (root) data.set("root", root);
    data.set(
      "paths",
      JSON.stringify(
        files.map((f) => target || f.webkitRelativePath || f.name),
      ),
    );
    for (const f of files) data.append("files", f);
    setPreview(undefined);
    void act(async () => {
      const result = await request<Preview>("imports/preview", "POST", data);
      payload.current = data;
      setPreview(result);
    });
  }
  async function confirmImport() {
    if (!payload.current || !preview) return;
    payload.current.set("token", preview.token);
    const result = await request<Batch>("imports", "POST", payload.current);
    payload.current = null;
    setPreview(undefined);
    setBatch(undefined);
    setRecent((ids) => [result.id, ...ids].slice(0, 20));
    await track(result.id);
  }
  async function remove() {
    if (
      !doc ||
      !window.confirm(
        "删除「" +
          doc.path +
          "」后，新问答将不再使用此文档。历史引用仍保留当时的版本。确认删除？",
      )
    )
      return;
    await request("documents/" + doc.id + "?version=" + doc.version, "DELETE");
    setDoc(undefined);
    await directory();
  }
  const filtered = docs.filter((d) =>
    d.path.toLowerCase().includes(filter.toLowerCase()),
  );
  const groups = Object.groupBy(
    filtered,
    (d) => d.path.slice(0, d.path.lastIndexOf("/") + 1) || "根目录",
  );
  const running = batch && ["queued", "running"].includes(batch.state);
  return (
    <div className="library">
      <div className="tools">
        <h2>
          <ReaderIcon width={21} height={21} /> 项目文档{" "}
          <small>{docs.length} 篇</small>
        </h2>
        {owner && (
          <>
            <strong>追加文档</strong>
            <label className="upload">
              <UploadIcon />
              选择文件
              <input
                disabled={busy}
                type="file"
                multiple
                accept=".md"
                onChange={(e) => choose(e)}
              />
            </label>
            <label className="upload solid">
              选择文件夹
              <input
                disabled={busy}
                type="file"
                multiple
                {...{ webkitdirectory: "" }}
                onChange={(e) => choose(e)}
              />
            </label>
          </>
        )}
      </div>
      {owner && (
        <p>
          上传 UTF-8
          Markdown。文件夹保留子目录，未上传的文档继续保留。路径区分大小写。
        </p>
      )}
      {busy && <p role="status">正在处理…</p>}
      {error && <p role="alert">{error}</p>}
      {preview ? (
        <section className="review">
          <h3>导入预检</h3>
          <Results items={preview.items} />
          {preview.retained.length > 0 && (
            <p>继续保留 · {preview.retained.join("、")}</p>
          )}
          {preview.error && <p role="alert">{labels[preview.error]}</p>}
          <div className="tools">
            <button
              className="primary"
              disabled={
                busy || !!preview.error || !preview.items.some((r) => !r.error)
              }
              onClick={() => act(confirmImport)}
            >
              确认导入
            </button>
            <button
              className="quiet"
              onClick={() => {
                setPreview(undefined);
                payload.current = null;
              }}
            >
              取消
            </button>
          </div>
        </section>
      ) : (
        owner &&
        batch && (
          <section className="review">
            <div className="tools">
              <h3>导入记录</h3>
              <select
                aria-label="选择批次"
                value={batch.id}
                onChange={(e) => act(() => track(Number(e.target.value)))}
              >
                {recent.map((id) => (
                  <option key={id} value={id}>
                    批次 #{id}
                  </option>
                ))}
              </select>
              <span role="status">
                {running
                  ? "处理中"
                  : batch.state === "succeeded"
                    ? "处理结束"
                    : "任务中断"}
              </span>
            </div>
            <Results items={batch.items} />
            {batch.items.some((r) => r.error) && (
              <p>失败项未生效，已有版本继续使用。</p>
            )}
            {!running && batch.items.some((r) => r.retryable) && (
              <button
                className="quiet"
                disabled={busy}
                onClick={() =>
                  act(async () => {
                    await request("imports/" + batch.id + "/retry", "POST");
                    await track(batch.id);
                  })
                }
              >
                重试失败项
              </button>
            )}
          </section>
        )
      )}
      {owner && <ProjectImport key={pid} pid={pid} expired={expired} />}
      <div className="shelf">
        <nav aria-label="文档目录">
          <input
            type="search"
            aria-label="查找文档"
            placeholder="按名称或目录查找"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          />
          {!filtered.length && (
            <p>{docs.length ? "未找到匹配文档" : "资料尚未准备好"}</p>
          )}
          {Object.entries(groups).map(([folder, rows]) => (
            <details open key={folder}>
              <summary>{folder}</summary>
              {rows?.map((d) => (
                <button
                  key={d.id}
                  disabled={busy}
                  aria-current={doc?.id === d.id}
                  onClick={() =>
                    act(async () => setDoc(await request("documents/" + d.id)))
                  }
                >
                  <FileTextIcon />
                  {d.name}
                  <small>v{d.version}</small>
                </button>
              ))}
            </details>
          ))}
        </nav>
        <section className="reading">
          {doc ? (
            <>
              <div className="tools">
                <strong>
                  {doc.path} · v{doc.version}
                </strong>
                {owner && (
                  <>
                    <label className="upload">
                      上传新版本
                      <input
                        disabled={busy}
                        type="file"
                        accept=".md"
                        onChange={(e) => choose(e, doc.replace_path)}
                      />
                    </label>
                    <button
                      className="issue quiet"
                      disabled={busy}
                      onClick={() => act(remove)}
                    >
                      <TrashIcon />
                      删除文档
                    </button>
                  </>
                )}
              </div>
              <p>发布于 {new Date(doc.published_at + "Z").toLocaleString()}</p>
              <Reader text={doc.text} />
            </>
          ) : (
            <div className="empty">
              <ReaderIcon />
              <h3>{docs.length ? "选择一篇文档开始阅读" : "暂无文档"}</h3>
              <p>
                {docs.length
                  ? "从目录中打开当前版本。"
                  : owner
                    ? "选择文件或文件夹，预检后确认导入。"
                    : "请等待项目负责人上传资料。"}
              </p>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
