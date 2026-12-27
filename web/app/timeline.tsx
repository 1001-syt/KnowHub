import { useState } from "react";
import { api } from "./client";

const labels: Record<string, string> = {
  commit: "提交",
  "issue.open": "问题创建",
  "issue.closed": "问题关闭",
  "issue.reopened": "问题重新打开",
  merged: "合并",
  plan: "计划",
  change: "文档变更",
};
type Entry = {
  at: string | null;
  kind: string;
  text: string;
  path: string;
  version_id?: number;
  position?: number;
  line?: number;
  snapshot_id?: string;
  url?: string;
  key?: string;
};
type Result = {
  cutoff: string | null;
  coverage?: { name: string; since: string; until: string; observed: string }[];
  events: Entry[];
  undated: Entry[];
  conflicts: string[][];
};
function Entries({ rows }: { rows: Entry[] }) {
  return (
    <ol className="grid gap-3">
      {rows.map((row, index) => (
        <li key={index} className="break-words">
          <small>
            {row.at && <time dateTime={row.at}>{row.at} · </time>}
            {labels[row.kind]} · {row.path}
          </small>
          <p>{row.text}</p>
          {row.url && (
            <a href={row.url} target="_blank" rel="noreferrer">
              查看平台记录 {row.key?.slice(0, 12)}
            </a>
          )}
          {row.version_id && (
            <small>
              版本 #{row.version_id} ·{" "}
              {row.line ? "行 " + row.line : "片段 " + row.position}
            </small>
          )}
          {row.snapshot_id && (
            <small className="break-all"> · 快照 {row.snapshot_id}</small>
          )}
        </li>
      ))}
    </ol>
  );
}
export default function Timeline({ pid }: { pid: number }) {
  const [data, set] = useState<Result>();
  const [loading, busy] = useState(false);
  const [error, fail] = useState(false);
  async function toggle() {
    fail(false);
    if (data) {
      set(undefined);
      return;
    }
    busy(true);
    try {
      set(await api<Result>("/projects/" + pid + "/code/timeline"));
    } catch {
      fail(true);
    } finally {
      busy(false);
    }
  }
  return (
    <section className="management" aria-label="项目时间线">
      <button disabled={loading} aria-expanded={!!data} onClick={toggle}>
        项目时间线
      </button>
      {error && <p role="alert">时间线暂不可用，请重新核对读取授权。</p>}
      {data && (
        <div className="guide">
          <p>资料截止 {data.cutoff ?? "暂无资料"} · 提交和合并不代表上线。</p>
          {data.coverage?.map((source, i) => (
            <p key={i}>
              {source.name} · {source.since} 至 {source.until} · 采集于{" "}
              {source.observed}
            </p>
          ))}
          {!!data.conflicts.length && (
            <p role="status">计划日期存在冲突，请分别核对原文。</p>
          )}
          {!data.events.length && <p>没有可确认日期的事件。</p>}
          <Entries rows={data.events} />
          {!!data.undated.length && (
            <>
              <h3>业务日期未说明</h3>
              <Entries rows={data.undated} />
            </>
          )}
        </div>
      )}
    </section>
  );
}
