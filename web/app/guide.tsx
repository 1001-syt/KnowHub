import { useState, useEffect } from "react";
import Chat from "./chat";
import { Sources } from "./sources";
import { api } from "./client";
import type { Result } from "./stream";
const sections = ["背景", "目标", "进展", "决策", "阅读顺序", "缺口与冲突"];
type GuideData = {
  revision: number;
  generated_at: string;
  uploaded_at: string;
  published_at: string;
  content: Record<string, Result[]>;
};
type State = {
  revision: number;
  state: string;
  stale?: boolean;
  message?: string;
  guide?: GuideData;
};
const date = (s: string) =>
  new Date(s).toLocaleString("zh-CN", { hour12: false });
export default function Guide({
  changed,
  project,
  pid,
  owner,
  expired,
}: {
  pid: number;
  changed: (r: number) => void;
  project: string;
  owner: boolean;
  expired: () => void;
}) {
  const [data, set] = useState<State>();
  const [reload, refresh] = useState(0);
  const [busy, wait] = useState(false);
  const path = "/projects/" + pid + "/guide";
  useEffect(() => {
    let live = true,
      timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const state = await api<State>(path);
        if (live) {
          set(state);
          if (typeof state.revision === "number") changed(state.revision);
        }
      } catch (e) {
        if (!live) return;
        if (e === 403 || e === 401) {
          set(undefined);
          expired();
          return;
        }
        set({ state: "error", revision: 0 });
      }
      if (live) timer = setTimeout(load, 2200);
    }
    void load();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [path, reload]);
  async function retry() {
    wait(true);
    try {
      await api(path + "/retry", {});
    } catch (e) {
      if (e === 401 || e === 403) expired();
    } finally {
      wait(false);
      refresh((n) => n + 1);
    }
  }
  const g = data?.guide;
  return (
    <section className="guide">
      <div className="guideTitle">
        <h2>新人导览</h2>
        {g && <span className="tag">资料修订 {g.revision}</span>}
      </div>
      {!data && <p>正在读取导览…</p>}
      {data?.state === "empty" && (
        <p>
          暂无有效资料。
          {owner ? "请在下方导入 Markdown 文档。" : "请等待负责人上传资料。"}
        </p>
      )}
      {data?.state === "pending" && (
        <p>
          源码已发布，导览尚未生成。可进入问答或浏览下方目录，当前问答尚未接入源码工具。
        </p>
      )}
      {data?.state === "generating" && (
        <p role="status">导览正在生成，可先阅读项目资料。</p>
      )}
      {data?.state === "error" && (
        <p role="alert">暂时无法获取导览，正在重连。</p>
      )}
      {data?.state === "failed" && (
        <div>
          <p role="alert">导览生成失败。{data.message}</p>
          {owner && (
            <button className="quiet" disabled={busy} onClick={retry}>
              重试导览
            </button>
          )}
        </div>
      )}
      {data?.stale && (
        <p className="stale">此导览已过期，当前资料为修订 {data.revision}。</p>
      )}
      {g && (
        <>
          <p className="meta">
            资料上传 {date(g.uploaded_at)} · 生效 {date(g.published_at)} ·
            导览生成 {date(g.generated_at)}
          </p>
          <div className="guideGrid" key={g.revision}>
            {sections.map((name, i) => (
              <section key={name}>
                <h3>
                  <small>0{i + 1}</small>
                  {name}
                </h3>
                {g.content[name].map((row, index) => (
                  <div key={index}>
                    {row.text} <Sources pid={pid} refs={row.refs} />
                  </div>
                ))}
              </section>
            ))}
          </div>
        </>
      )}
      <Chat
        pid={pid}
        project={project}
        expired={expired}
        enabled={
          !!data &&
          ["ready", "generating", "failed", "pending"].includes(data.state)
        }
      />
    </section>
  );
}
