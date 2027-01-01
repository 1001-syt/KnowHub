import { useEffect, useState, useRef } from "react";
import { Mark, Team } from "./feedback";
import Connections from "./connections";
import Review from "./review";
import { api } from "./client";

const kinds = {
  unknown: "待分类",
  overview: "项目概述",
  design: "设计文档",
  code: "源码",
  development: "研发记录",
  decision: "决策",
  experience: "经验",
};
const states = {
  draft: "草稿",
  active: "生效",
  replaced: "已替代",
  retired: "已废弃",
};
type Version = {
  key: string;
  category: string;
  path: string;
  source_id: number | null;
  kind: keyof typeof kinds;
  status: keyof typeof states | null;
  effective: string | null;
  uploaded_at: string;
};
type Ref = Version & { first: number; last: number; text: string };
type Experience = {
  candidate?: number;
  id: number;
  state: string;
  symptom: string;
  cause: string | null;
  fix: string | null;
  condition: string | null;
  needs_review?: boolean;
  identity_review?: boolean;
  event_id: string;
  refs: { key: string; first: number; last: number }[];
};
type Conflict = {
  key: string;
  topic: string;
  environment: string;
  facts: { id: number; value: string; evidence: Ref }[];
};
type Answer = {
  answer_id?: number;
  text: string;
  refs: Ref[];
  history?: number;
};

function Evidence({ r }: { r: Ref }) {
  return (
    <details>
      <summary>
        {r.path} · {r.key} · 行 {r.first}–{r.last}
      </summary>
      <pre>{r.text}</pre>
    </details>
  );
}

export default function Knowledge({
  pid,
  owner,
}: {
  pid: number;
  owner: boolean;
}) {
  const [open, toggle] = useState(false);
  return (
    <details className="kb" onToggle={(e) => toggle(e.currentTarget.open)}>
      <summary>项目知识与依据</summary>
      {open && <Workspace pid={pid} owner={owner} />}
    </details>
  );
}

function Workspace({ pid, owner }: { pid: number; owner: boolean }) {
  const base = "/projects/" + pid + "/knowledge";
  const [versions, list] = useState<Version[]>([]);
  const [cases, review] = useState<Experience[]>([]);
  const [conflicts, compare] = useState<Conflict[]>([]);
  const [answers, show] = useState<Answer[]>([]);
  const [visible, expand] = useState(4);
  const [key, choose] = useState("");
  const [message, notify] = useState("");
  const [filter, select] = useState("");
  const current = versions.find((v) => v.key === key);
  const cycle = useRef(0);
  async function reload() {
    const run = ++cycle.current;
    show([]);
    try {
      const [rows, cases, groups] = await Promise.all([
        api<Version[]>(base),
        api<Experience[]>(base + "/experiences?review=" + owner),
        api<Conflict[]>(base + "/conflicts"),
      ]);
      if (run === cycle.current) {
        list(rows);
        review(cases);
        compare(groups);
      }
    } catch {
      if (run === cycle.current) {
        list([]);
        review([]);
        compare([]);
        notify("请重新核对项目权限。");
      }
    }
  }
  useEffect(() => {
    void reload();
    const check = () => void reload();
    window.addEventListener("focus", check);
    return () => {
      cycle.current++;
      window.removeEventListener("focus", check);
    };
  }, [pid]);
  async function act(path: string, data?: object) {
    const run = ++cycle.current;
    notify("");
    show([]);
    try {
      const response = await api<Answer[] | Ref>(
        base + path + (path === "/ask" ? "?snapshot=true" : ""),
        data,
      );
      if (run !== cycle.current) return;
      if (path === "/ask") {
        expand(4);
        show(response as Answer[]);
      } else if (path.startsWith("/links?")) {
        const links = response as unknown as {
          document: Ref;
          code: Ref;
          changed: boolean;
        }[];
        show(
          links.map((x) => ({
            text: x.changed ? "关联版本已变化" : "文档与源码关联",
            refs: [x.document, x.code],
          })),
        );
        if (!links.length) notify("暂无可见关联。");
      } else if (path === "/read")
        show([{ text: "原文", refs: [response as Ref] }]);
      else {
        await reload();
        notify(
          path === "/resolve"
            ? "已保存冲突处理 r" + (response as unknown as { id: number }).id
            : "已保存。",
        );
      }
    } catch (e) {
      if (run === cycle.current) {
        await reload();
        notify(
          e === 422
            ? "请核对行号、原文格式与必填内容。"
            : "资料或权限已变化，请刷新后重试。",
        );
      }
    }
  }
  return (
    <section aria-label="项目知识与依据">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void act("/ask", Object.fromEntries(new FormData(e.currentTarget)));
        }}
      >
        <label>
          模块或对象
          <input required name="topic" placeholder="如 login" />
        </label>
        <label>
          核对问题
          <input
            required
            name="question"
            placeholder="当前方案、实现、选型原因或上线时间"
          />
        </label>
        <button className="primary">核对依据</button>
      </form>
      <p role="status">{message}</p>
      {answers.slice(0, visible).map((a, i) => (
        <article key={i}>
          <strong>{a.text}</strong>
          {a.answer_id && (
            <Mark
              key={a.answer_id}
              pid={pid}
              origin="knowledge"
              answer={a.answer_id}
              position={i}
            />
          )}
          {a.history && (
            <a
              href={"/api" + base + "/history/" + a.history}
              target="_blank"
              rel="noreferrer"
            >
              {" "}
              回看本次分歧与处理结果
            </a>
          )}
          {a.refs.map((r, j) => (
            <Evidence key={j} r={r} />
          ))}
        </article>
      ))}
      {answers.length > visible && (
        <button className="quiet" onClick={() => expand(visible + 4)}>
          继续查看
        </button>
      )}
      {owner && <Team key={"feedback" + pid} pid={pid} />}
      {owner && <Review key={pid} base={base} />}
      <Connections
        key={"connections" + pid}
        base={base}
        owner={owner}
        versions={versions}
      />
      <h3>资料版本</h3>
      <div className="tools">
        <select
          aria-label="知识类型筛选"
          value={filter}
          onChange={(e) => {
            select(e.target.value);
            choose("");
          }}
        >
          <option value="">全部类型</option>
          {Object.entries(kinds).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
        <select
          aria-label="资料版本"
          value={key}
          onChange={(e) => choose(e.target.value)}
        >
          <option value="">选择资料版本</option>
          {versions
            .filter((v) => !filter || v.kind === filter)
            .map((v) => (
              <option key={v.key} value={v.key}>
                {v.path} · {v.key} · {v.status ? states[v.status] : "未登记"}
              </option>
            ))}
        </select>
        <button className="quiet" onClick={() => void reload()}>
          重新加载
        </button>
      </div>
      {current && (
        <div key={current.key}>
          <p>
            {current.source_id ? "来源 " + current.source_id : "手工文档"} ·
            上传于 {current.uploaded_at.slice(0, 10)} · 生效日期{" "}
            {current.effective || "未知"}
          </p>
          {owner && (
            <>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void act("/classify", {
                    key,
                    kind: new FormData(e.currentTarget).get("kind"),
                  });
                }}
              >
                <select
                  name="kind"
                  aria-label="登记类型"
                  defaultValue={current.kind}
                >
                  {Object.entries(kinds).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
                <button className="quiet">登记类型</button>
              </form>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  const d = new FormData(e.currentTarget);
                  void act("/status", {
                    key,
                    status: d.get("status"),
                    effective: d.get("date") || null,
                  });
                }}
              >
                <select
                  name="status"
                  aria-label="版本状态"
                  defaultValue={current.status || "draft"}
                >
                  {Object.entries(states).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
                <label>
                  生效日期
                  <input
                    type="date"
                    name="date"
                    defaultValue={current.effective || ""}
                  />
                </label>
                <button className="quiet">登记状态</button>
              </form>
              <details>
                <summary>确认替代或关联原文</summary>
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    const old = new FormData(e.currentTarget).get("old");
                    void act("/replace", { old, new: key });
                  }}
                >
                  <label>
                    将被替代的版本
                    <select required name="old">
                      <option value="">选择旧版本</option>
                      {versions
                        .filter((v) => v.key !== key)
                        .map((v) => (
                          <option key={v.key} value={v.key}>
                            {v.path} · {v.key}
                          </option>
                        ))}
                    </select>
                  </label>
                  <button className="quiet">确认由 {key} 替代并生效</button>
                </form>
                {current.category === "document" && (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      const d = new FormData(e.currentTarget);
                      void act("/links", {
                        document: {
                          key,
                          first: Number(d.get("a")),
                          last: Number(d.get("b")),
                        },
                        code: {
                          key: d.get("code"),
                          first: Number(d.get("c")),
                          last: Number(d.get("d")),
                        },
                      });
                    }}
                  >
                    <label>
                      源码版本
                      <select name="code" required>
                        <option value="">选择源码</option>
                        {versions
                          .filter((v) => v.kind === "code")
                          .map((v) => (
                            <option key={v.key} value={v.key}>
                              {v.path} · {v.key}
                            </option>
                          ))}
                      </select>
                    </label>
                    {["文档首行", "文档末行", "源码首行", "源码末行"].map(
                      (title, i) => (
                        <label key={title}>
                          {title}
                          <input
                            name={"abcd"[i]}
                            type="number"
                            min="1"
                            required
                            defaultValue="1"
                          />
                        </label>
                      ),
                    )}
                    <button className="quiet">关联行段</button>
                  </form>
                )}
              </details>
              <details>
                <summary>登记可比较的配置事实</summary>
                <p>原文示例　production login.timeout=30s</p>
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    const d = new FormData(e.currentTarget);
                    const n = Number(d.get("line"));
                    void act("/facts", {
                      topic: d.get("topic"),
                      environment: d.get("env"),
                      value: d.get("value"),
                      start: d.get("start") || null,
                      end: d.get("end") || null,
                      ref: { key, first: n, last: n },
                    });
                  }}
                >
                  <label>
                    原始行号
                    <input required name="line" type="number" min="1" />
                  </label>
                  <label>
                    环境
                    <input required name="env" />
                  </label>
                  <label>
                    配置项
                    <input required name="topic" />
                  </label>
                  <label>
                    取值
                    <input required name="value" />
                  </label>
                  <label>
                    适用起日
                    <input type="date" name="start" />
                  </label>
                  <label>
                    适用止日
                    <input type="date" name="end" />
                  </label>
                  <button className="quiet">登记事实</button>
                </form>
              </details>
            </>
          )}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const d = new FormData(e.currentTarget);
              const ref = {
                key,
                first: Number(d.get("first")),
                last: Number(d.get("last")),
              };
              const op = d.get("op");
              if (op === "read") void act("/read", ref);
              else if (typeof op === "string" && op.startsWith("event/"))
                void act("/events/" + op.slice(6) + "/evidence", {
                  refs: [ref],
                });
              else if (op === "experience")
                void act("/experiences", { refs: [ref] });
              else void act("/decisions", { ref, stage: op });
            }}
          >
            <label>
              起始行
              <input
                type="number"
                name="first"
                min="1"
                defaultValue="1"
                required
              />
            </label>
            <label>
              结束行
              <input
                type="number"
                name="last"
                min="1"
                defaultValue="1"
                required
              />
            </label>
            <select name="op" aria-label="行段操作">
              <option value="read">回读原文</option>
              <option value="experience">提取待审经验</option>
              {owner &&
                cases
                  .filter((c) => !c.candidate)
                  .map((c) => (
                    <option key={c.id} value={"event/" + c.event_id}>
                      补充依据 · {c.symptom} · {c.event_id}
                    </option>
                  ))}
              {owner && (
                <>
                  <option value="confirmed">登记已确认决策</option>
                  <option value="discussion">登记讨论</option>
                  <option value="hypothesis">登记推测</option>
                </>
              )}
            </select>
            <button className="quiet">执行</button>
          </form>
          <button
            className="quiet"
            onClick={() => void act("/links?key=" + key)}
          >
            查看双向关联
          </button>
        </div>
      )}
      <h3>{owner ? "经验审核" : "已批准经验"}</h3>
      {!cases.length && <p>暂无可用记录。</p>}
      {cases.map((c) => (
        <article key={c.id}>
          <strong>{c.symptom}</strong> · <small>事件 {c.event_id}</small> ·{" "}
          {c.identity_review
            ? "请核对事件归属并保存为待审版本"
            : c.needs_review
              ? "依据已更新，待复核"
              : c.state === "approved"
                ? "已批准"
                : c.state === "pending"
                  ? "待审核"
                  : "已退回"}
          <p>
            原因　{c.cause || "未知"}　处理　{c.fix || "未知"}　条件　
            {c.condition || "未知"}
          </p>
          {c.refs.map((r, i) => (
            <button
              key={i}
              className="quiet"
              onClick={() => void act("/read", r)}
            >
              核对 {r.key} 第 {r.first}–{r.last} 行
            </button>
          ))}
          {owner && !c.candidate && (!c.needs_review || c.identity_review) && (
            <details>
              <summary>修改表述</summary>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void act("/experiences/" + c.id, {
                    ...Object.fromEntries(new FormData(e.currentTarget)),
                    action: "edit",
                  });
                }}
              >
                <label>
                  现象
                  <input required name="symptom" defaultValue={c.symptom} />
                </label>
                <label>
                  原因
                  <input name="cause" defaultValue={c.cause || ""} />
                </label>
                <label>
                  处理
                  <input name="fix" defaultValue={c.fix || ""} />
                </label>
                <label>
                  适用条件
                  <input name="condition" defaultValue={c.condition || ""} />
                </label>
                <button className="quiet">保存为待审版本</button>
              </form>
            </details>
          )}
          {owner && c.state === "pending" && !c.needs_review && (
            <>
              <button
                className="quiet"
                onClick={() =>
                  void act("/experiences/" + c.id, { action: "approved" })
                }
              >
                批准
              </button>
              <button
                className="quiet"
                onClick={() =>
                  void act("/experiences/" + c.id, { action: "returned" })
                }
              >
                退回
              </button>
            </>
          )}
        </article>
      ))}
      {conflicts.map((c) => (
        <article key={c.key}>
          <h3>
            {c.topic} · {c.environment}
          </h3>
          {c.facts.map((f) => (
            <Evidence key={f.id} r={f.evidence} />
          ))}
          {owner && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                const d = new FormData(e.currentTarget);
                void act("/resolve", {
                  key: c.key,
                  chosen: Number(d.get("chosen")) || null,
                  reason: d.get("reason"),
                });
              }}
            >
              <select aria-label="适用版本" name="chosen">
                <option value="">保持未决</option>
                {c.facts.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.evidence.key} · {f.value}
                  </option>
                ))}
              </select>
              <label>
                处理依据
                <input name="reason" required />
              </label>
              <button className="quiet">保存结论</button>
            </form>
          )}
        </article>
      ))}
    </section>
  );
}
