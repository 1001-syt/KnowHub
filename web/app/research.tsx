import { useState, useEffect, useRef } from "react";
import { Mark } from "./feedback";
import { api } from "./client";
type Project = { name: string; id: number };

export default function Research({ projects }: { projects: Project[] }) {
  const [open, setOpen] = useState(false);
  if (projects.length < 2) return null;
  return open ? (
    <Selection projects={projects} close={() => setOpen(false)} />
  ) : (
    <button className="quiet" onClick={() => setOpen(true)}>
      私人研究
    </button>
  );
}

type Ref = {
  path: string;
  version_id: number;
  first: number;
  last: number;
  text: string;
  source_id: number | null;
  snapshot_id?: string;
};
const titles = {
  configuration: "配置对比",
  decision: "选型依据",
  implementation: "实现方式",
  condition: "适用条件",
  incident: "历史问题",
  reuse: "可复用部分",
};
type Result = {
  id: number;
  state: string;
  question: string;
  clue?: string;
  target?: number | null;
  suggestion: string;
  model_used: boolean;
  groups: {
    name: string;
    project_id: number;
    revision: number;
    choices?: string[];
    refs: Ref[];
    checks?: {
      kind: string;
      text: string;
      refs: number[];
      evidence: { date: string | null }[];
    }[];
    incidents?: {
      event_id: string;
      text: string;
      refs: number[];
      checks?: {
        state: string;
        requirement: string;
        source: number[];
        target: number[];
      }[];
    }[];
    comparison: Partial<
      Record<
        keyof typeof titles,
        {
          text: string;
          refs: number[];
          cells?: { text: string; refs: number[] }[];
        }
      >
    >;
  }[];
};

function Original({
  answer,
  gi,
  j,
}: {
  answer: Result;
  gi: number;
  j: number;
}) {
  const [ref, show] = useState<Ref>();
  const [failed, fail] = useState(false);
  const group = answer.groups[gi];
  if (!group?.refs[j]) return null;
  return (
    <div>
      <button
        className="quiet"
        onClick={async () => {
          if (ref) {
            show(undefined);
            return;
          }
          try {
            show(
              await api<Ref>(
                "/research/" + answer.id + "/references/" + gi + "/" + j,
              ),
            );
            fail(false);
          } catch {
            fail(true);
          }
        }}
      >
        {group.name} · 原文〔{j + 1}〕
      </button>
      {failed && <small>原文暂不可读，请重新核对权限。</small>}
      {ref && (
        <>
          <small>
            {ref.path} · v{ref.version_id} · 行 {ref.first}–{ref.last}
          </small>
          <pre style={{ whiteSpace: "pre-wrap" }}>{ref.text}</pre>
        </>
      )}
    </div>
  );
}

export function Selection({
  initialQuestion = "",
  projects,
  close,
}: {
  projects: Project[];
  close: () => void;
  initialQuestion?: string;
}) {
  const [clue, setClue] = useState("");
  const [target, setTarget] = useState<number | null>(null);
  const [ids, select] = useState<number[]>([]);
  const [external, setExternal] = useState(false);
  const [question, setQuestion] = useState(initialQuestion);
  const [message, show] = useState("");
  const [answer, setAnswer] = useState<Result>();
  const [recent, setRecent] = useState<{ id: number; question: string }[]>([]);
  const version = useRef(0);
  function clear() {
    version.current++;
    setAnswer(undefined);
    setClue("");
    show("");
  }
  useEffect(() => {
    void api<typeof recent>("/research")
      .then(setRecent)
      .catch(() => setRecent([]));
    return () => {
      version.current++;
    };
  }, []);
  async function load(id: number, token: number) {
    try {
      for (let i = 0; i < 90 && token === version.current; i++) {
        const data = await api<Result>("/research/" + id);
        if (token !== version.current) return;
        if (data.state === "done") {
          setAnswer(data);
          setTarget(data.target ?? null);
          select(data.groups.map((g) => g.project_id));
          setQuestion(data.question);
          show("");
          return;
        }
        if (data.state !== "queued") break;
        await new Promise((resolve) => setTimeout(resolve, 1000));
      }
      if (token === version.current) show("研究暂未完成，请稍后重新查看。");
    } catch {
      if (token === version.current) {
        clear();
        setRecent([]);
        select([]);
        setTarget(null);
        setExternal(false);
        show("请重新选择有效项目。");
      }
    }
  }
  useEffect(() => {
    if (!answer) return;
    const check = () => {
      void load(answer.id, version.current);
    };
    const timer = setInterval(check, 15000);
    window.addEventListener("focus", check);
    return () => {
      clearInterval(timer);
      window.removeEventListener("focus", check);
    };
  }, [answer]);
  async function run(choices: Record<string, string> = {}, parent?: number) {
    clear();
    const token = version.current;
    show("正在核对权限…");
    try {
      const result = await api<{ id: number }>("/research", {
        projects: ids,
        target,
        choices,
        parent,
        clue: parent
          ? Object.keys(choices).length
            ? (answer?.clue ?? "")
            : clue
          : "",
        external,
        question,
      });
      if (token !== version.current) return;
      await api("/research/" + result.id + "/run", {});
      if (token !== version.current) return;
      show("正在按项目核对依据…");
      await load(result.id, token);
    } catch {
      select([]);
      setTarget(null);
      setExternal(false);
      show("范围或资料可能已变更，请重新选择有效项目。");
    }
  }
  return (
    <section className="kb" aria-label="私人研究">
      <h2>私人研究</h2>
      <p>仅本人可见。请确认本轮问题并选择 2 至 10 个项目。</p>
      {question.length > 256 && <p role="alert">请将问题缩短到 256 字以内。</p>}
      {projects.map((p) => (
        <label key={p.id}>
          <input
            type="checkbox"
            checked={ids.includes(p.id)}
            disabled={!ids.includes(p.id) && ids.length >= 10}
            onChange={(e) => {
              clear();
              setExternal(false);
              if (!e.target.checked && p.id === target) setTarget(null);
              select(
                e.target.checked
                  ? [...ids, p.id]
                  : ids.filter((i) => i !== p.id),
              );
            }}
          />
          {p.name}
        </label>
      ))}
      <label>
        目标项目
        <select
          value={target ?? ""}
          onChange={(e) => {
            clear();
            setTarget(Number(e.target.value) || null);
          }}
        >
          <option value="">仅横向比较</option>
          {projects
            .filter((p) => ids.includes(p.id))
            .map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
        </select>
      </label>
      <p role="status">
        本轮范围　
        {projects
          .filter((p) => ids.includes(p.id))
          .map((p) => p.name)
          .join("、") || "未选择"}
      </p>
      <label>
        研究问题
        <input
          maxLength={256}
          value={question}
          onChange={(e) => {
            clear();
            setQuestion(e.target.value);
          }}
        />
      </label>
      <label>
        <input
          type="checkbox"
          checked={external}
          onChange={(e) => {
            clear();
            setExternal(e.target.checked);
          }}
        />
        允许模型在获准外发的证据中选择相关片段（可能计费）
      </label>
      <button
        className="primary"
        disabled={
          ids.length < 2 ||
          ids.length > 10 ||
          !question.trim() ||
          question.length > 256
        }
        onClick={() => run()}
      >
        开始研究
      </button>
      <button className="quiet" onClick={close}>
        返回普通项目
      </button>
      <p>{message}</p>
      {recent.map((x) => (
        <button
          key={x.id}
          className="quiet"
          onClick={() => {
            clear();
            setExternal(false);
            void load(x.id, version.current);
          }}
        >
          回看 · {x.question}
        </button>
      ))}
      {answer && (
        <article key={answer.id}>
          <h3>{answer.question}</h3>
          {answer.clue && <p>待核实线索 · {answer.clue}</p>}
          <label>
            补充环境、模块或时间
            <input
              value={clue}
              maxLength={120}
              onChange={(e) => setClue(e.target.value)}
            />
          </label>
          <button
            disabled={!clue.trim()}
            onClick={() => void run({}, answer.id)}
          >
            在本轮范围追问
          </button>
          {answer.groups.some((g) => g.choices) && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void run(
                  Object.fromEntries(new FormData(e.currentTarget)) as Record<
                    string,
                    string
                  >,
                  answer.id,
                );
              }}
            >
              {answer.groups.map(
                (g) =>
                  g.choices && (
                    <label key={g.project_id}>
                      {g.name} · 比较对象
                      <select
                        required
                        name={String(g.project_id)}
                        defaultValue=""
                      >
                        <option value="">请选择</option>
                        {g.choices.map((x) => (
                          <option key={x}>{x}</option>
                        ))}
                      </select>
                    </label>
                  ),
              )}
              <button>仅本轮确认</button>
            </form>
          )}
          {answer.groups.map((g, gi) => (
            <section key={g.project_id}>
              <h3>
                {g.name} {answer.target === g.project_id && "（目标）"} · 修订{" "}
                {g.revision}
              </h3>
              {(Object.keys(titles) as (keyof typeof titles)[]).map(
                (k) =>
                  g.comparison[k] && (
                    <div key={k}>
                      <strong>{titles[k]}</strong>
                      {(g.comparison[k].cells?.length
                        ? g.comparison[k].cells
                        : [g.comparison[k]]
                      ).map((cell, i) => (
                        <div key={i}>
                          <p
                            style={{
                              whiteSpace: "pre-wrap",
                              overflowWrap: "anywhere",
                            }}
                          >
                            {cell.text}
                          </p>
                          <Mark
                            key={answer.id}
                            pid={g.project_id}
                            origin="research"
                            answer={answer.id}
                            position={k + "." + i}
                          />
                          {cell.refs.map((j) => (
                            <Original key={j} answer={answer} gi={gi} j={j} />
                          ))}
                        </div>
                      ))}
                    </div>
                  ),
              )}
              {g.checks
                ?.filter(
                  (c) =>
                    ["decision", "plan", "development"].includes(c.kind) &&
                    !(c.kind === "decision" && g.comparison.decision),
                )
                .map((c, i) => (
                  <div key={i}>
                    <p>{c.text}</p>
                    <Mark
                      key={answer.id}
                      pid={g.project_id}
                      origin="research"
                      answer={answer.id}
                      position={"checks." + g.checks!.indexOf(c)}
                    />
                    {c.refs.map((j, n) => (
                      <div key={j}>
                        <Original answer={answer} gi={gi} j={j} />〔{j + 1}
                        〕业务日期 {c.evidence[n]?.date ?? "未知"}
                      </div>
                    ))}
                  </div>
                ))}
              {g.incidents?.map((c, i) => (
                <details key={c.event_id} open={i < 3}>
                  <summary>
                    故障经验 {i + 1}
                    {i >= 3 ? " · 继续查看" : ""}
                  </summary>
                  <p>{c.text}</p>
                  <Mark
                    key={answer.id}
                    pid={g.project_id}
                    origin="research"
                    answer={answer.id}
                    position={"incidents." + i}
                  />
                  {c.checks?.map((x) => (
                    <div key={x.requirement}>
                      {x.requirement} · {x.state}
                      {x.source.map((j) => (
                        <Original key={j} answer={answer} gi={gi} j={j} />
                      ))}
                      {x.target.map((j) => (
                        <Original
                          key={"t" + j}
                          answer={answer}
                          gi={answer.groups.findIndex(
                            (t) => t.project_id === answer.target,
                          )}
                          j={j}
                        />
                      ))}
                    </div>
                  ))}
                  {c.refs.map((j) => (
                    <Original key={j} answer={answer} gi={gi} j={j} />
                  ))}
                  {c.refs.map((j) => (
                    <a
                      key={j}
                      href={
                        "/api/research/" +
                        answer.id +
                        "/references/" +
                        gi +
                        "/" +
                        j
                      }
                      target="_blank"
                      rel="noreferrer"
                    >
                      核对依据〔{j + 1}〕
                    </a>
                  ))}
                </details>
              ))}
              {g.refs.map((r, j) => (
                <details key={j}>
                  <summary>
                    〔{j + 1}〕{r.path} · v{r.version_id} · 行 {r.first}–
                    {r.last}
                  </summary>
                  <small>
                    {r.source_id
                      ? "来源 " + r.source_id + " · 快照 " + r.snapshot_id
                      : "项目文档"}
                  </small>
                  <pre
                    style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}
                  >
                    {r.text}
                  </pre>
                  <a
                    href={
                      "/api/research/" +
                      answer.id +
                      "/references/" +
                      gi +
                      "/" +
                      j
                    }
                    target="_blank"
                    rel="noreferrer"
                  >
                    核对引用
                  </a>
                </details>
              ))}
            </section>
          ))}
          <p>
            {answer.model_used
              ? "已采用模型选出的引用"
              : "已按站内检索顺序展示"}
          </p>
          {answer.suggestion && (
            <aside>
              <h3>复用建议</h3>
              <Mark
                key={answer.id}
                pid={answer.target ?? answer.groups[0].project_id}
                origin="research"
                answer={answer.id}
                position="suggestion.0"
              />
              <p style={{ whiteSpace: "pre-wrap" }}>{answer.suggestion}</p>
            </aside>
          )}
          <a href={"/api/research/" + answer.id + "/export"}>导出研究记录</a>
        </article>
      )}
    </section>
  );
}
