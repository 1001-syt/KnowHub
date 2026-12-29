import { Capabilities, type FileCapabilities } from "./capabilities";
import { useEffect, useEffectEvent, useState } from "react";
import Technology, { type Stack } from "./technology";
import { fileLabels } from "./project-files";
import { api, serviceError } from "./client";

const failureLabels: Record<string, string> = {
  grammar: "缺少语法组件",
  timeout: "解析超时",
  resource: "超过解析资源限制",
  startup: "无法启动解析器",
  crash: "解析进程异常退出",
};

const labels = {
  published: "已发布",
  unchanged: "文件未变化，保留原快照",
  pending: "等待处理",
  running: "正在处理",
  candidate: "候选已就绪，尚未发布",
  failed: "处理失败，尚未发布，请重新选择文件并核对清单",
  cancelled: "任务已取消，尚未发布",
};

export type Tree = {
  entries: (
    | { path: string; type: "directory" }
    | {
        path: string;
        type: "file";
        category: string;
        capabilities: FileCapabilities;
        version_id: number;
        moved_from: string | null;
        analysis?: {
          status: string;
          oversize?: number[];
          reused: boolean;
          definitions: number;
          chunks: number;
          uses: number;
          first_error: { first: number; last: number } | null;
          errors: number;
        };
      }
  )[];
  languages: Record<string, number>;
  categories: Record<string, number>;
};

function counts(values: Record<string, number>) {
  return (
    Object.entries(values)
      .map(
        ([kind, count]) =>
          (kind === "source" ? "源码" : (fileLabels[kind] ?? kind)) +
          " " +
          count,
      )
      .join(" · ") || "无"
  );
}

export function CandidateTree({
  tree,
  total,
  published,
  choose,
}: {
  tree: Tree;
  total: number;
  published?: boolean;
  choose?: (version: number) => void;
}) {
  const [limit, setLimit] = useState(100);

  return (
    <details className="my-3">
      <summary className="cursor-pointer font-semibold">
        {" "}
        {published ? "项目目录" : "候选目录"} · {total} 个文件
      </summary>
      <p>文件类型 · {counts(tree.categories)}</p>
      <p>语言 · {counts(tree.languages)}</p>
      <ul className="results" aria-label={published ? "项目路径" : "候选路径"}>
        {tree.entries.slice(0, limit).map((entry) => (
          <li
            key={entry.path}
            style={{
              paddingInlineStart:
                Math.min(6, entry.path.split("/").length - 1) * 8,
            }}
          >
            {entry.type === "directory" ? (
              <strong className="min-w-0 break-all">{entry.path}/</strong>
            ) : (
              <>
                <span className="min-w-0 break-all">{entry.path}</span>
                <strong>{fileLabels[entry.category] ?? entry.category}</strong>
                <Capabilities value={entry.capabilities} />
                <small>版本 #{entry.version_id}</small>
                {choose && entry.capabilities.lines && (
                  <button
                    className="quiet"
                    onClick={() => choose(entry.version_id)}
                  >
                    在此文件查找
                  </button>
                )}
                {entry.analysis?.status === "text" ? (
                  <small className="w-full">
                    仅文本 · {entry.analysis.chunks} 个可读片段 ·
                    不提供定义和调用分析
                    {entry.analysis.reused && " · 已复用"}
                    {!!entry.analysis.oversize?.length && (
                      <strong>
                        {" "}
                        · 第 {entry.analysis.oversize.join("、")} 行超过 16
                        KiB，无法检索或引用
                      </strong>
                    )}
                    {!entry.analysis.chunks &&
                      !entry.analysis.oversize?.length &&
                      " · 空文件"}
                  </small>
                ) : (
                  entry.analysis && (
                    <small className="w-full">
                      {published
                        ? "静态解析"
                        : entry.analysis.reused
                          ? "复用解析"
                          : "本次解析"}{" "}
                      · {entry.analysis.definitions} 个定义 ·{" "}
                      {entry.analysis.chunks} 个片段
                      {entry.category === "java" && (
                        <> · 已定位声明，暂不分析调用关系</>
                      )}
                      {entry.category === "tsx" && (
                        <> · {entry.analysis.uses} 处组件使用</>
                      )}
                      {entry.analysis.first_error && (
                        <strong className="block">
                          部分解析 · 第 {entry.analysis.first_error.first}
                          {entry.analysis.first_error.last !==
                            entry.analysis.first_error.first && (
                            <>–{entry.analysis.first_error.last}</>
                          )}{" "}
                          行
                          {entry.analysis.errors > 1 && (
                            <> 等 {entry.analysis.errors} 处</>
                          )}
                          未能解析
                        </strong>
                      )}
                    </small>
                  )
                )}
                {entry.moved_from && (
                  <small className="w-full break-all">
                    移自 {entry.moved_from}
                  </small>
                )}
              </>
            )}
          </li>
        ))}
      </ul>
      {limit < tree.entries.length && (
        <button className="quiet" onClick={() => setLimit((n) => n + 100)}>
          显示更多路径（剩余 {tree.entries.length - limit}）
        </button>
      )}
    </details>
  );
}

type Progress = {
  failures?: { path: string; reason: string }[];
  tree?: Tree;
  stack?: Stack;
  task_id: string;
  state: keyof typeof labels;
  done: number;
  total: number;
};

export default function Candidate({
  taskId,
  stagePath,
  unavailable,
}: {
  taskId: string;
  stagePath: string;
  unavailable: (status: number) => void;
}) {
  const [publishing, setPublishing] = useState(false);
  const [progress, setProgress] = useState<Progress>();
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const lostAccess = useEffectEvent(unavailable);

  useEffect(() => {
    let active = true;
    let timer: number | undefined;
    async function poll() {
      try {
        const next = await api<Progress>(stagePath + "/progress");
        if (!active) return;
        if (next.task_id !== taskId) return lostAccess(404);
        setProgress(next);
        if (next.state === "pending" || next.state === "running")
          timer = window.setTimeout(poll, 750);
      } catch (e) {
        if (!active) return;
        if (e === 401 || e === 403 || e === 404 || e === 410)
          return lostAccess(e);
        setError(serviceError(e, "暂时无法读取进度。"));
      }
    }
    void poll();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [stagePath, taskId, retry]);

  return (
    <>
      <p role="status" aria-label="项目导入进度" className="break-all">
        任务 {taskId} · {labels[progress?.state ?? "pending"]}
        {progress && progress.total > 0 && (
          <>
            {" "}
            · 已处理 {progress.done}/{progress.total} 个文件
          </>
        )}
      </p>
      {progress?.failures?.map(({ path, reason }) => (
        <p key={path} className="break-all" role="alert">
          {path} · {failureLabels[reason] ?? "解析进程异常"}
          ，请联系管理员后重试。
        </p>
      ))}
      {progress?.state === "candidate" && progress.tree && (
        <CandidateTree tree={progress.tree} total={progress.total} />
      )}
      {progress?.state === "candidate" && progress.stack && (
        <Technology stack={progress.stack} />
      )}
      {progress?.state === "candidate" && (
        <button
          disabled={publishing}
          onClick={async () => {
            setPublishing(true);
            setError("");
            try {
              const result = await api<{ state: "published" | "unchanged" }>(
                stagePath + "/publish",
                {},
              );
              setProgress({ ...progress, state: result.state });
              window.dispatchEvent(new Event("kh-published"));
            } catch (e) {
              if (e === 403 || e === 404) return lostAccess(e);
              setError(serviceError(e, "发布未完成，请重新核对基准与文件。"));
            } finally {
              setPublishing(false);
            }
          }}
        >
          {publishing ? "正在发布…" : "发布快照"}
        </button>
      )}
      {error && (
        <div className="tools">
          <p role="alert">{error}</p>
          <button
            className="quiet"
            onClick={() => {
              setError("");
              setRetry((n) => n + 1);
            }}
          >
            刷新进度
          </button>
        </div>
      )}
    </>
  );
}
