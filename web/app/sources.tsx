import { useState, useRef, useEffect } from "react";
import { api } from "./client";
import dynamic from "next/dynamic";
const Reader = dynamic(() => import("./markdown"));
type SourceReference = {
  kind: "source";
  path: string;
  version: number;
  snapshot_id: string;
  commit_sha: string | null;
  symbol: string | null;
  first: number;
  last: number;
  text: string;
  status: "deleted" | "updated" | "moved" | "current";
};
type Reference =
  | SourceReference
  | {
      kind: "development";
      snapshot_id: string;
      record: {
        url: string;
        title: string;
        repository: string;
        state: string;
        body?: string;
        at: string;
        target?: string;
        merged_at?: string;
        files?: string[];
      };
    }
  | {
      kind?: "document";
      path: string;
      version: number;
      status: string;
      document_id: number;
      blocks: {
        position: number;
        line: number;
        section: string;
        text: string;
      }[];
    };
export function Sources({
  refs,
  pid,
  drawer = false,
}: {
  refs: string[];
  pid: number;
  drawer?: boolean;
}) {
  const [source, set] = useState<Reference>();
  const [text, open] = useState("");
  const [error, fail] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (source && drawer) dialog.current?.showModal();
  }, [source, drawer]);
  const Container = drawer ? "dialog" : "div";
  const seq = useRef(0);
  async function inspect(key: string) {
    const v = ++seq.current;
    fail(false);
    open("");
    set(undefined);
    try {
      const data = await api<Reference>("/jobs/references/" + key);
      if (v === seq.current) set(data);
    } catch {
      if (v === seq.current) fail(true);
    }
  }
  async function read(id: number) {
    const v = ++seq.current;
    try {
      const doc = await api<{ text: string }>(
        "/projects/" + pid + "/documents/" + id,
      );
      if (v === seq.current) open(doc.text);
    } catch {
      if (v === seq.current) fail(true);
    }
  }
  return (
    <>
      {refs.map((key, i) => (
        <button
          key={key + i}
          className="ref"
          aria-label={"查看原文 " + (i + 1)}
          onClick={() => inspect(key)}
        >
          [{i + 1}]
        </button>
      ))}
      {error && <p role="alert">原文暂不可用</p>}
      {source && (
        <Container
          ref={(el: HTMLElement | null) => {
            dialog.current = el instanceof HTMLDialogElement ? el : null;
          }}
          aria-label="引用原文"
          onClose={() => {
            seq.current++;
            set(undefined);
          }}
          className="citation"
        >
          {source.kind === "development" ? (
            <>
              <strong>
                {source.record.repository} · {source.record.title}
              </strong>
              <p>
                引用时状态 {source.record.state} · {source.record.at}
              </p>
              <small>快照 {source.snapshot_id}</small>
              <pre className="sourceExcerpt">
                {JSON.stringify(source.record, null, 2)}
              </pre>
              <a href={source.record.url} target="_blank" rel="noreferrer">
                平台原始链接
              </a>
            </>
          ) : source.kind === "source" ? (
            <>
              <strong className="break-all">
                {source.path} · 版本 #{source.version}
              </strong>
              <small className="break-all">
                {source.commit_sha
                  ? "提交 " + source.commit_sha
                  : "快照 " + source.snapshot_id}
              </small>
              <p>
                {
                  {
                    deleted: "文件已删除",
                    updated: "文件已有更新",
                    moved: "文件已移动",
                    current: "当前版本",
                  }[source.status]
                }{" "}
                · 引用时原文
              </p>
              <small>
                {source.symbol || "文件"} · 第 {source.first}–{source.last} 行
              </small>
              <pre className="sourceExcerpt">
                <mark>{source.text}</mark>
              </pre>
            </>
          ) : (
            <>
              <strong>
                {source.path} · v{source.version}
              </strong>
              {source.status !== "current" && (
                <p>
                  {source.status === "deleted"
                    ? "该文档已删除，仅展示历史引用。"
                    : "该文档已有更新，以下为引用时的原文。"}
                </p>
              )}
              {source.blocks.map((b) => (
                <div key={b.position}>
                  <small>
                    {b.section || "前言"} · 第 {b.line} 行
                  </small>
                  <mark>{b.text}</mark>
                </div>
              ))}
              {source.status !== "deleted" && (
                <button
                  className="quiet"
                  onClick={() => read(source.document_id)}
                >
                  阅读当前文档
                </button>
              )}
              {text && (
                <article>
                  <Reader text={text} />
                </article>
              )}
            </>
          )}
          <button
            className="quiet"
            onClick={() => {
              seq.current++;
              set(undefined);
            }}
          >
            收起原文
          </button>
        </Container>
      )}
    </>
  );
}
