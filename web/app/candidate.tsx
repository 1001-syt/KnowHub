import { useEffect, useEffectEvent, useState } from "react";
import Technology, { type Stack } from "./technology";
import { fileLabels } from "./project-files";
import { api, serviceError } from "./client";

const labels = {
  pending: "等待处理",
  running: "正在处理",
  candidate: "候选已就绪，尚未发布",
  failed: "处理失败，尚未发布，请重新选择文件并核对清单",
  cancelled: "任务已取消，尚未发布",
};

type Tree = {
  entries: (
    | { path: string; type: "directory" }
    | {
        path: string;
        type: "file";
        category: string;
        version_id: number;
        moved_from: string | null;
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

function CandidateTree({ tree, total }: { tree: Tree; total: number }) {
  const [limit, setLimit] = useState(100);

  return (
    <details className="my-3">
      <summary className="cursor-pointer font-semibold">
        候选目录 · {total} 个文件
      </summary>
      <p>文件类型 · {counts(tree.categories)}</p>
      <p>语言 · {counts(tree.languages)}</p>
      <ul className="results" aria-label="候选路径">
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
                <small>版本 #{entry.version_id}</small>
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
      {progress?.state === "candidate" && progress.tree && (
        <CandidateTree tree={progress.tree} total={progress.total} />
      )}
      {progress?.state === "candidate" && progress.stack && (
        <Technology stack={progress.stack} />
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
