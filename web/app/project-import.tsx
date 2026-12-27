import { useState } from "react";

import Candidate from "./candidate";
import ImportPreview, { type Decision, type Stage } from "./import-preview";
import { api, serviceError } from "./client";
import {
  selectFiles,
  importErrors,
  type LocalEntry,
  reasonLabels,
  fileLabels,
} from "./project-files";

type Source = { id: number; name: string; enabled: boolean; kind: string };
export default function ProjectImport({
  pid,
  expired,
}: {
  pid: number;
  expired: () => void;
}) {
  const base = "/projects/" + pid + "/sources";
  const [archive, setArchive] = useState<File>();
  const [root, setRoot] = useState("");
  const [files, setFiles] = useState<LocalEntry[]>([]);
  const [error, setError] = useState("");
  const [sources, setSources] = useState<Source[]>();
  const [sid, setSid] = useState("");
  const [excluded, setExcluded] = useState<LocalEntry[]>([]);
  const [decisions, setDecisions] = useState(new Map<string, Decision>());
  const [stage, setStage] = useState<Stage>();
  const [busy, setBusy] = useState(false);
  const [checked, setChecked] = useState(false);
  const [taskId, setTaskId] = useState<string>();
  const [stale, setStale] = useState(false);
  const locked = busy || stale || !!taskId;
  const valid =
    !locked &&
    stage?.complete &&
    stage.items.some((item) => !!item.digest) &&
    stage.missing.every((path) => decisions.has(path));
  const sourceType = archive ? "ZIP" : "本地目录";
  const groups = Object.groupBy(files, (f) => f.category);
  const allowed = files.filter((f) => f.file && !f.reason);
  const target = sources?.find((s) => String(s.id) === sid);

  function reset() {
    setArchive(undefined);
    setRoot("");
    setFiles([]);
    setError("");
    setSid("");
    setStage(undefined);
    setDecisions(new Map());
    setTaskId(undefined);
    setChecked(false);
    setStale(false);
    setExcluded([]);
    setSources(undefined);
  }

  function fail(e: unknown) {
    if (e === 401 || e === 403) {
      reset();
      return expired();
    }
    setError(
      serviceError(
        e,
        e === 404 || e === 409
          ? "来源已变更，请刷新来源后重试。"
          : "操作未完成，请重试。",
      ),
    );
  }

  async function loadSources(kind: "zip" | "directory") {
    setBusy(true);
    setError("");
    setSid("");
    try {
      const rows = await api<Source[]>(base);
      setSources(rows.filter((s) => s.enabled && s.kind === kind));
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  }

  async function cancelStage() {
    if (!stage || !target || taskId || busy) return;
    setBusy(true);
    try {
      await api(base + "/" + target.id + "/stages/" + stage.id, {}, "DELETE");
      reset();
    } catch (e) {
      if (e === 410 || e === 404) {
        reset();
        setError("暂存批次已失效，请重新选择。");
      } else if (e === 409) setError("该批次已确认，无法取消。");
      else fail(e);
    } finally {
      setBusy(false);
    }
  }

  async function confirmStage() {
    if (!stage || !target || !valid || !checked) return;
    setBusy(true);
    setError("");
    try {
      const result = await api<{ task_id: string; state: "pending" }>(
        base + "/" + target.id + "/stages/" + stage.id + "/confirm",
        {
          token: stage.token,
          confirmed: true,
          decisions: Object.fromEntries(decisions),
        },
      );
      setTaskId(result.task_id);
    } catch (e) {
      if (e === 409 || e === 410 || e === 404) {
        setChecked(false);
        setStale(true);
        setError(
          e === 410
            ? "暂存批次已过期，请重新选择文件并上传。"
            : "来源或暂存内容已变化，请重新选择文件并重新预览。",
        );
      } else fail(e);
    } finally {
      setBusy(false);
    }
  }

  async function upload() {
    if (!target || (!archive && !allowed.length) || busy) return;
    const data = new FormData();
    setError("");
    setBusy(true);
    try {
      if (archive) {
        data.set("archive", archive);
        if (root) {
          if (/[\\/]/.test(root) || root === "." || root === "..") {
            setError("请只填写最外层文件夹名称。");
            return;
          }
          data.set("root", root);
        }
      } else {
        const paths: string[] = [];
        const failed: string[] = [];
        for (const entry of allowed) {
          const file = entry.file!;
          let content: ArrayBuffer;
          try {
            content = await file.arrayBuffer();
          } catch {
            failed.push(entry.path);
            continue;
          }
          data.append("files", new File([content], file.name));
          paths.push(entry.path);
        }
        if (!paths.length) {
          setError("文件全部读取失败，请检查访问权限后重新选择目录。");
          return;
        }
        data.set("paths", JSON.stringify(paths));
        if (failed.length) data.set("failed", JSON.stringify(failed));
      }
      const { csrf } = await api<{ csrf: string }>("/auth/csrf");
      const response = await fetch(
        "/api" + base + "/" + target.id + "/stages",
        {
          method: "POST",
          body: data,
          headers: { "X-CSRF-Token": csrf },
          cache: "no-store",
        },
      );
      if (!response.ok) {
        if (response.status === 401 || response.status === 403)
          throw response.status;
        const code = (await response.json().catch(() => null))?.error?.code;
        if (typeof code === "string" && Object.hasOwn(importErrors, code)) {
          setError(importErrors[code]);
          return;
        }
        throw response.status;
      }
      setStage(await response.json());
      setExcluded(files.filter((file) => file.reason));
      setArchive(undefined);
      setRoot("");
      setFiles([]);
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="review" aria-label="导入项目" aria-busy={busy}>
      <div className="tools">
        <h3>导入项目</h3>
        <label className="upload">
          选择项目目录
          <input
            type="file"
            multiple
            disabled={busy}
            {...{ webkitdirectory: "" }}
            onChange={(e) => {
              const selected = Array.from(e.target.files || []);
              e.target.value = "";
              if (!selected.length) return;
              reset();
              try {
                const entries = selectFiles(selected);
                setFiles(entries);
                if (entries.some((f) => f.file)) void loadSources("directory");
              } catch (e) {
                setError(
                  importErrors[(e as Error).message] || importErrors.path,
                );
              }
            }}
          />
        </label>
        <label className="upload">
          选择 ZIP
          <input
            type="file"
            accept=".zip"
            disabled={busy}
            onChange={(e) => {
              const selected = e.target.files?.[0];
              e.target.value = "";
              if (!selected) return;
              reset();
              if (!selected.name.toLowerCase().endsWith(".zip")) {
                setError("请选择 .zip 压缩包。");
                return;
              }
              setArchive(selected);
              void loadSources("zip");
            }}
          />
        </label>
      </div>
      {!stage && !archive && <p>选择后先在浏览器核对清单，不会自动上传。</p>}
      {error && <p role="alert">{error}</p>}
      {(archive || files.length > 0) && (
        <>
          <div className="tools">
            <strong className="break-all">
              {archive ? archive.name : files.length + " 个文件"} ·{" "}
              {(
                archive?.size ?? files.reduce((n, f) => n + f.size, 0)
              ).toLocaleString()}{" "}
              B
            </strong>
            <button className="quiet" onClick={reset} disabled={busy}>
              取消选择
            </button>
          </div>
          {archive ? (
            <>
              <p>上传时会把整个压缩包发送到服务器预检，请先移除私密文件。</p>
              <label>
                去掉一层根目录（可选）
                <input
                  type="text"
                  value={root}
                  disabled={busy}
                  placeholder="留空保留完整路径"
                  onChange={(e) => {
                    setRoot(e.target.value);
                    setError("");
                  }}
                />
              </label>
            </>
          ) : (
            <>
              <p>
                {Object.entries(groups)
                  .map(([k, g]) => fileLabels[k] + " " + g!.length)
                  .join(" · ")}
              </p>
              <ul className="results">
                {files.map((f) => (
                  <li key={f.path}>
                    <span className="break-all">{f.path}</span>
                    <strong className={f.reason ? "issue" : ""}>
                      {f.reason
                        ? reasonLabels[f.reason]
                        : fileLabels[f.category]}
                    </strong>
                    <small>{f.size.toLocaleString()} B</small>
                  </li>
                ))}
              </ul>
            </>
          )}
          {!archive && !allowed.length ? (
            <p>此目录没有可上传的文件。</p>
          ) : (
            <>
              {!archive && (
                <p>
                  可上传 {allowed.length} 个文件，排除{" "}
                  {files.length - allowed.length} 个。
                </p>
              )}
              {sources?.length === 0 && (
                <p>
                  请在「源码来源」添加或启用{sourceType}来源，然后刷新来源。
                </p>
              )}
              <div className="tools">
                <select
                  className="max-w-full"
                  aria-label="导入来源"
                  disabled={busy || !sources?.length}
                  value={sid}
                  onChange={(e) => {
                    setSid(e.target.value);
                    setError("");
                  }}
                >
                  <option value="">选择{sourceType}来源</option>
                  {sources?.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name} · #{s.id}
                    </option>
                  ))}
                </select>
                <button
                  className="quiet"
                  disabled={busy}
                  onClick={() => loadSources(archive ? "zip" : "directory")}
                >
                  刷新来源
                </button>
                <button
                  className="primary"
                  disabled={busy || !target}
                  onClick={upload}
                >
                  上传暂存
                </button>
              </div>
            </>
          )}
        </>
      )}
      {stage && (
        <>
          <p role="status" className="break-all">
            {target?.name} · 批次 {stage.id} 已暂存，尚未发布。
          </p>
          {!taskId && (
            <div className="tools">
              <small>未确认的暂存批次 24 小时后过期。</small>
              <button className="quiet" disabled={busy} onClick={cancelStage}>
                取消暂存
              </button>
            </div>
          )}
          <ImportPreview
            stage={stage}
            excluded={excluded}
            decisions={decisions}
            locked={locked}
            decide={(path, value) => {
              setChecked(false);
              setDecisions((current) => {
                const next = new Map(current);
                if (value === "keep" || value === "remove")
                  next.set(path, value);
                else next.delete(path);
                return next;
              });
            }}
          />
          {taskId && target ? (
            <Candidate
              key={taskId}
              taskId={taskId}
              stagePath={base + "/" + target.id + "/stages/" + stage.id}
              unavailable={(status) => {
                reset();
                if (status === 401 || status === 403) expired();
                else setError("任务已无法访问，请检查来源权限后重试。");
              }}
            />
          ) : (
            <div className="sourcePolicy">
              {!stage.items.some((item) => !!item.digest) && (
                <p>没有可导入文件，请重新选择。</p>
              )}
              <label>
                <input
                  type="checkbox"
                  disabled={!valid}
                  checked={checked}
                  onChange={(e) => setChecked(e.target.checked)}
                />
                我已核对全部差异，同意按以上清单和缺失项选择整套替换此来源。
              </label>
              <button
                className="primary"
                disabled={!valid || !checked}
                onClick={confirmStage}
              >
                确认替换范围
              </button>
            </div>
          )}
        </>
      )}
    </section>
  );
}
