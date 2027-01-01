import { useState } from "react";
import { api } from "./client";
export const labels = {
  expired: "内容过期",
  mismatch: "引用不符",
  missing: "缺少资料",
  solved: "已解决",
};
type Item = {
  state: string;
  shared: boolean;
  history: Ticket["history"];
  refs: Ref[];
  retry?: { id: number; rows: { text: string; refs: Ref[] }[] };
  id: number;
  position: string;
  answer: string;
  kind: keyof typeof labels;
  text: string;
  question: string;
};
function path(pid: number) {
  return "/projects/" + pid + "/feedback";
}
export function Mark({
  pid,
  origin,
  answer,
  position,
}: {
  pid: number;
  origin: string;
  answer: string | number;
  position: string | number;
}) {
  const [message, set] = useState("");
  return (
    <details>
      <summary>反馈此结论</summary>
      {Object.entries(labels).map(([kind, label]) => (
        <button
          type="button"
          key={kind}
          className="quiet"
          onClick={async () => {
            try {
              await api(path(pid), {
                origin,
                answer: String(answer),
                position: String(position),
                kind,
              });
              set(label + " · 已保存到我的反馈");
            } catch {
              set("当前结论不可用");
            }
          }}
        >
          {label}
        </button>
      ))}{" "}
      <small role="status">{message}</small>
    </details>
  );
}
export function Feedback({ pid }: { pid: number }) {
  const [rows, show] = useState<Item[]>();
  return (
    <section>
      <button
        type="button"
        onClick={() =>
          api<Item[]>(path(pid))
            .then(show)
            .catch(() => show([]))
        }
      >
        我的反馈
      </button>
      {rows?.length === 0 && <p>暂无可见反馈</p>}
      {rows?.map((r) => (
        <article key={r.id}>
          <strong>
            {labels[r.kind]} · 第 {Number(r.position.split(".").pop()) + 1} 条
          </strong>
          <p>{r.question}</p>
          <p>原结论 · {r.text}</p>
          <Refs refs={r.refs} />
          <RetryAnswer
            key={r.id + "-" + r.history.length + "-" + r.retry?.id}
            item={r}
            url={path(pid) + "/" + r.id}
          />
          <small>
            回答 {r.answer} · {r.position}
          </small>
          {!r.shared &&
            r.kind !== "solved" &&
            !r.position.startsWith("suggestion.") && (
              <Share url={path(pid) + "/" + r.id} />
            )}{" "}
        </article>
      ))}
    </section>
  );
}

type Ref = {
  key?: string;
  path?: string;
  first?: number;
  last?: number;
  text?: string;
  record?: unknown;
};
function Refs({ refs }: { refs: Ref[] }) {
  return (
    <>
      {refs.map((r, i) => (
        <details key={i}>
          <summary>
            {r.path ?? "研发记录"} {r.key}{" "}
            {r.first && "行 " + r.first + "–" + r.last}
          </summary>
          <pre style={{ whiteSpace: "pre-wrap" }}>
            {r.text ?? JSON.stringify(r.record)}
          </pre>
        </details>
      ))}
    </>
  );
}
type Preview = {
  scope: string[];
  preview: string;
  text: string;
  refs: Ref[];
  project: number;
  recipients: number[];
};
function Share({ url }: { url: string }) {
  const [data, set] = useState<Preview>(),
    [note, write] = useState(""),
    [msg, say] = useState("");
  async function run() {
    try {
      if (data) {
        await api(url + "/share", {
          preview: data.preview,
          scope: data.scope,
          note,
          confirm: true,
        });
        set(undefined);
        say("已共享");
        write("");
      } else {
        set(await api<Preview>(url + "/preview", {}));
        say("");
      }
    } catch {
      say("无法共享，请核对来源权限后重新预览");
      set(undefined);
    }
  }
  return (
    <div>
      {data && (
        <fieldset>
          <legend>
            仅共享以下内容给项目 {data.project} 的负责人{" "}
            {data.recipients.join("、")}
          </legend>
          <p>{data.text}</p>
          <Refs refs={data.refs} />
          {["模块", "环境", "所求事实"].map((name, i) => (
            <label key={i}>
              {name}
              <input
                maxLength={80}
                value={data.scope[i]}
                onChange={(e) =>
                  set({
                    ...data,
                    scope: data.scope.map((v, j) =>
                      i === j ? e.target.value : v,
                    ),
                  })
                }
              />
            </label>
          ))}
          <label>
            共享说明（请勿填写私人信息）
            <textarea
              maxLength={500}
              value={note}
              onChange={(e) => write(e.target.value)}
            />
          </label>
          <button
            type="button"
            onClick={() => {
              set(undefined);
              write("");
            }}
          >
            取消共享
          </button>
        </fieldset>
      )}
      <button type="button" onClick={run}>
        {data ? "确认共享" : "预览共享"}
      </button>
      <span role="status">{msg}</span>
    </div>
  );
}

const causes = {
  absent: "核实缺少资料",
  no_match: "未命中，待核查",
  incomplete: "读取不全",
  citation: "引用核对失败",
  conflict: "资料冲突",
};
const states = {
  resolved: "已确认解决",
  reopened: "仍有问题",
  verify: "待验证",
  split: "单独跟踪",
  absent: "已核查并确认缺少资料",
  open: "待领取",
  claim: "已领取",
  working: "处理中",
  review: "申请复核",
  unchanged: "无需修改",
};
type Ticket = {
  scope: string[];
  gap: string;
  failure?: keyof typeof causes;
  id: number;
  version: number;
  state: keyof typeof states;
  owner: number | null;
  note: string;
  kind: keyof typeof labels;
  text: string;
  refs: Ref[];
  history: {
    id: number;
    repair?: string;
    actor: number;
    time: string;
    action: keyof typeof states;
    note: string;
  }[];
};
type Summary = {
  total: number;
  groups: {
    gap: string;
    scope: string[];
    count: number;
    first: string;
    latest: string;
    states: (keyof typeof states)[];
  }[];
};
export function Team({ pid }: { pid: number }) {
  const [rows, show] = useState<Ticket[]>(),
    [msg, say] = useState("");
  const [stats, update] = useState<Summary>(),
    [order, sort] = useState("frequency");
  const base = path(pid);
  async function reload(by = order) {
    show(undefined);
    update(undefined);
    try {
      const [data, list] = await Promise.all([
        api<Summary>(base + "/gaps?order=" + by),
        api<Ticket[]>(base + "/team"),
      ]);
      update(data);
      show(list);
    } catch {
      show(undefined);
      say("请核对负责人权限");
    }
  }
  async function act(r: Ticket, data: object) {
    say("");
    try {
      await api(base + "/" + r.id + "/handle", { ...data, version: r.version });
    } catch {
      say("操作未生效，请检查领取人、权限与最新状态");
    }
    await reload();
  }
  return (
    <section>
      <button type="button" onClick={() => reload()}>
        反馈待办
      </button>
      {msg}
      {stats && (
        <div>
          <p>待办 {stats.total} 条</p>
          <label>
            缺口排序
            <select
              value={order}
              onChange={(e) => {
                sort(e.target.value);
                void reload(e.target.value);
              }}
            >
              <option value="frequency">频次优先</option>
              <option value="waiting">等待最久</option>
            </select>
          </label>
          {stats.groups.map((g) => (
            <p key={g.gap}>
              {g.scope.map((x) => x || "未指定").join(" · ")} · {g.count} 次 ·
              最早 {g.first} · 最近 {g.latest} UTC ·{" "}
              {g.states.map((k) => states[k]).join("、")}
            </p>
          ))}
        </div>
      )}
      {rows?.map((r) => (
        <article key={r.version}>
          <strong>
            {labels[r.kind]} · {states[r.state]}{" "}
            {r.failure && causes[r.failure]}
          </strong>
          <p>{r.text}</p>
          <Refs refs={r.refs} />
          <p>
            {r.scope.join(" · ")} {r.note}
          </p>
          <button
            type="button"
            onClick={() => act(r, { action: "split", note: "从原组拆分" })}
          >
            单独跟踪
          </button>
          {r.history.map((h) => (
            <p key={h.id}>
              {h.time} UTC · 负责人 {h.actor} · {states[h.action]} · {h.note}{" "}
              {h.repair}
            </p>
          ))}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void act(
                r,
                Object.fromEntries(
                  Array.from(new FormData(e.currentTarget).entries()).filter(
                    ([, v]) => v !== "",
                  ),
                ),
              );
            }}
          >
            <label>
              处理说明
              <input name="note" required maxLength={500} />
            </label>
            <select aria-label="处理动作" name="action">
              {(r.owner
                ? [
                    "working",
                    "review",
                    "unchanged",
                    "verify",
                    ...(r.failure === "no_match" ? ["absent"] : []),
                  ]
                : ["claim"]
              ).map((k) => (
                <option key={k} value={k}>
                  {states[k as keyof typeof states]}
                </option>
              ))}
            </select>
            {r.owner && (
              <label>
                修订编号（待验证时填写）
                <input
                  placeholder="文档 d、文件 f 或冲突处理 r 加编号"
                  name="repair"
                />
              </label>
            )}
            <button>保存处理</button>
          </form>
        </article>
      ))}
    </section>
  );
}

function RetryAnswer({ item, url }: { item: Item; url: string }) {
  const [reason, write] = useState("");
  const [data, set] = useState(item),
    [msg, say] = useState("");
  async function retry() {
    try {
      set(await api<Item>(url + "/retry", { confirm: true }));
      say("");
    } catch {
      set({ ...item, retry: undefined });
      say("当前范围不可用，请重新选择项目和来源");
    }
  }
  async function decide(resolved: boolean) {
    try {
      set(
        await api<Item>(url + "/decision", {
          retry: data.retry?.id,
          resolved,
          note: reason,
        }),
      );
      say("结果已记录");
    } catch {
      say("请填写说明或重新复问");
    }
  }
  return (
    <div>
      {data.history.map((h) => (
        <p key={h.id}>
          {states[h.action]} · {h.note} {h.repair} · {h.time} UTC
        </p>
      ))}
      <button type="button" onClick={retry}>
        确认在原范围站内复问
      </button>
      {msg}
      {data.retry && (
        <section>
          <strong>复问结果 · {data.retry.id}</strong>
          {data.retry.rows.map((r, i) => (
            <div key={i}>
              <p>
                {r.text === item.text ? "结论未变" : "新结论"} · {r.text}
              </p>
              <Refs refs={r.refs} />
            </div>
          ))}
          {data.shared && data.state !== "resolved" && (
            <div>
              <label>
                提交给负责人的说明
                <input
                  maxLength={500}
                  value={reason}
                  onChange={(e) => write(e.target.value)}
                />
              </label>
              <button type="button" onClick={() => decide(true)}>
                确认已解决
              </button>
              <button type="button" onClick={() => decide(false)}>
                仍有问题
              </button>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
