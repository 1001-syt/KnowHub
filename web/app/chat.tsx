import { useState, useRef, useEffect } from "react";
import { api, serviceError } from "./client";
import { subscribe, type Original, type Update } from "./stream";
import { Selection } from "./research";
import { Mark, Feedback } from "./feedback";
import { Sources } from "./sources";
type Thread = { id: number; title: string };
type Turn = Update & { id: string; question: string; revision?: number };
const prompts = [
  "这个项目要解决什么问题？",
  "资料记载的最新进展是什么？",
  "有哪些关键决策及原因？",
];

function Citation({ url, refInfo }: { url: string; refInfo: Original }) {
  const [data, setData] = useState<Original>();
  const [error, setError] = useState(false);
  async function open() {
    setError(false);
    if (data) {
      setData(undefined);
      return;
    }
    try {
      setData(await api<Original>(url));
    } catch {
      setError(true);
    }
  }
  return (
    <div>
      <button className="quiet" aria-expanded={!!data} onClick={open}>
        {refInfo.path} · {refInfo.key} · 行 {refInfo.first}–{refInfo.last}
      </button>
      {error && <p role="alert">无法打开原文，请核对访问权限。</p>}
      {data && (
        <div>
          <p>
            {data.source_id ? "来源 " + data.source_id : "项目文档"} · 版本{" "}
            {data.key} · {data.date ? "业务日期 " + data.date : "业务日期未知"}
          </p>
          {data.updated && <p>资料已更新，此处显示回答时的版本 {data.key}。</p>}
          <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
            {data.text}
          </pre>
        </div>
      )}
    </div>
  );
}

export default function Chat({
  pid,
  project,
  enabled,
  expired,
}: {
  pid: number;
  project: string;
  enabled: boolean;
  expired: () => void;
}) {
  const base = "/projects/" + pid + "/conversations";
  const [research, transfer] = useState<{
    projects: { id: number; name: string }[];
    question: string;
  }>();
  const [threads, list] = useState<Thread[]>([]);
  const [cid, select] = useState<number>();
  const [turns, show] = useState<Turn[]>([]);
  const [question, edit] = useState("");
  const [busy, wait] = useState(true);
  const [error, fail] = useState("");
  const [draft, report] = useState("");
  const token = useRef(0);
  const sending = useRef(false);
  const pending = useRef<{ q: string; cid: number; key: string } | null>(null);
  const active = turns.find(
    (t) => t.state === "queued" || t.state === "running",
  );
  const blocked = busy || !!active;
  function choose(id?: number) {
    select(id);
    history.replaceState(null, "", "#/" + pid + (id ? "/chat/" + id : ""));
  }
  async function load(id?: number) {
    const seq = ++token.current;
    wait(true);
    fail("");
    edit("");
    report("");
    show([]);
    try {
      const items = await api<Thread[]>(base);
      if (seq !== token.current) return;
      list(items);
      const match = items.find((t) => t.id === id);
      choose(match?.id);
      if (match) {
        const rows = await api<Turn[]>(base + "/" + id + "/messages");
        if (seq === token.current) show(rows);
      } else if (id) fail("该会话不可访问。");
    } catch (e) {
      if (seq === token.current) {
        if (e === 401 || e === 403) expired();
        else fail("无法加载会话，请刷新重试。");
      }
    } finally {
      if (seq === token.current) wait(false);
    }
  }
  useEffect(() => {
    void load(Number(location.hash.split("/")[3]) || undefined);
    return () => {
      token.current++;
    };
  }, [base]);
  useEffect(() => {
    if (!active) return;
    let text = "";
    report("正在查找资料 · 待核验");
    let retry: ReturnType<typeof setTimeout> | undefined;
    const close = subscribe(active.id, (e) => {
      if (e.state === "revoked") {
        expired();
        return;
      }
      if (e.state === "unavailable") {
        retry = setTimeout(() => void load(cid), 2000);
        report("连接中断，正在重新获取状态。");
        return;
      }
      if (e.state) {
        report("");
        show((rows) =>
          rows.map((r) => (r.id === active.id ? { ...r, ...e } : r)),
        );
      } else {
        if (e.kind === "status" && e.text !== "正在核对引用") text = "";
        if (e.kind === "delta") text += e.text ?? "";
        report(
          (e.kind === "status" ? e.text : "正在整理回答") + " · 待核验 " + text,
        );
      }
    });
    return () => {
      clearTimeout(retry);
      close();
    };
  }, [active?.id]);
  async function ask(value: string) {
    const q = value.trim();
    if (!q || blocked || sending.current || !enabled) return;
    sending.current = true;
    const seq = ++token.current;
    wait(true);
    edit(q);
    fail("");
    try {
      if (
        /跨项目|多个项目|其他项目|其它项目|不同项目|(?:比较|对比).{0,40}(?:项目|项目间)|项目.{0,30}(?:比较|对比)/.test(
          q,
        )
      ) {
        const projects = await api<{ id: number; name: string }[]>("/projects");
        if (seq !== token.current) return;
        if (projects.length < 2) {
          fail("私人研究需要至少两个可访问的项目。");
          return;
        }
        transfer({ projects, question: q });
        edit("");
        return;
      }
      let id = cid;
      if (!id) {
        const item = await api<Thread>(base, {
          title: Array.from(q).slice(0, 64).join(""),
        });
        if (seq !== token.current) return;
        id = item.id;
        choose(id);
        list((rows) => [item, ...rows]);
      }
      if (pending.current?.q !== q || pending.current.cid !== id)
        pending.current = { q, cid: id, key: crypto.randomUUID() };
      const job = await api<{ id: string }>(base + "/" + id + "/questions", {
        question: q,
        request_id: pending.current.key,
      });
      if (seq !== token.current) return;
      pending.current = null;
      edit("");
      show((rows) => [...rows, { id: job.id, question: q, state: "queued" }]);
      list((rows) => [
        ...rows.filter((t) => t.id === id),
        ...rows.filter((t) => t.id !== id),
      ]);
    } catch (e) {
      if (seq !== token.current) return;
      if (e === 401 || e === 403) expired();
      else
        fail(
          e === 503
            ? "请联系管理员启用模型。"
            : e === 409
              ? "请确认项目已有资料且上次提问已结束。"
              : serviceError(e, "问题提交失败，请重新提交。"),
        );
    } finally {
      sending.current = false;
      if (seq === token.current) wait(false);
    }
  }
  async function stop(id: string) {
    try {
      await api("/jobs/" + id + "/stop", {});
    } catch (e) {
      if (e === 401 || e === 403) expired();
      else if (e !== 409) fail("停止失败，请重试。");
    }
  }
  if (research)
    return (
      <Selection
        projects={research.projects}
        initialQuestion={research.question}
        close={() => transfer(undefined)}
      />
    );
  return (
    <div className="ask">
      <h3>项目问答 · {project}</h3>
      <Feedback key={pid} pid={pid} />
      <div className="chatLayout">
        <nav aria-label="个人会话">
          <button className="quiet" disabled={busy} onClick={() => load()}>
            新会话
          </button>
          {!threads.length && !busy && <p>暂无个人会话</p>}
          {threads.map((t) => (
            <button
              key={t.id}
              aria-current={t.id === cid}
              disabled={busy}
              onClick={() => load(t.id)}
            >
              {t.title}
            </button>
          ))}
        </nav>
        <div>
          {turns.map((t) => (
            <div className="turn" key={t.id}>
              <strong>{t.question}</strong>
              {t.content && (
                <div className="response">
                  {t.content.map((r, i) => (
                    <div key={i}>
                      <Mark
                        pid={pid}
                        origin="chat"
                        answer={t.id}
                        position={i}
                      />
                      {r.text} <Sources drawer pid={pid} refs={r.refs} />
                      {r.originals?.map((o, j) => (
                        <Citation
                          key={j}
                          refInfo={o}
                          url={
                            base +
                            "/" +
                            cid +
                            "/messages/" +
                            t.id +
                            "/original/" +
                            i +
                            "/" +
                            j
                          }
                        />
                      ))}
                    </div>
                  ))}
                </div>
              )}
              {t.message && (
                <>
                  <p>{t.message}</p>
                  {enabled && (
                    <button
                      className="quiet"
                      disabled={blocked}
                      onClick={() => ask(t.question)}
                    >
                      重试问题
                    </button>
                  )}
                </>
              )}
            </div>
          ))}
          {active && (
            <>
              <p role="status">{draft}</p>
              <button className="quiet" onClick={() => stop(active.id)}>
                停止生成
              </button>
            </>
          )}
          {error && <p role="alert">{error}</p>}
          {enabled && (
            <>
              <div className="prompts">
                {prompts.map((p) => (
                  <button disabled={blocked} key={p} onClick={() => ask(p)}>
                    {p}
                  </button>
                ))}
              </div>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void ask(question);
                }}
              >
                <input
                  aria-label="向当前项目提问"
                  placeholder="询问方案、决策、进度或故障经验"
                  required
                  disabled={blocked}
                  value={question}
                  maxLength={2000}
                  onChange={(e) => edit(e.target.value)}
                />
                <button
                  className="primary"
                  disabled={blocked || !question.trim()}
                >
                  继续提问
                </button>
              </form>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
