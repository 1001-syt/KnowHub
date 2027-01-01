import { useEffect, useState, useRef } from "react";
import { api } from "./client";
type Original = {
  key: string;
  path: string;
  first: number;
  last: number;
  text: string;
};
type Candidate = {
  blocked?: boolean;
  diff?: string;
  id: number;
  state: string;
  kind: string;
  original: Original;
  extra: Original[];
  fields: string[];
  proof: Record<string, Original>;
  values: Record<string, string>;
  reason?: string;
  actor: number;
  time: string;
};
const labels: Record<string, string> = {
  recheck: "待复核",
  experience: "经验",
  decision: "决策",
  development: "进度",
  note: "请补充现象或人工划分",
  pending: "待审",
  incomplete: "待补充",
  returned: "已退回",
  hold: "待核实",
  approved: "已批准",
  symptom: "现象",
  cause: "根因",
  fix: "处置",
  result: "结果",
  condition: "条件",
  module: "模块",
  operation: "操作",
  alias: "别名",
  sequence: "经过",
  question: "议题",
  options: "备选",
  choice: "决定",
  rejected: "否决",
  discussion: "讨论状态",
  date: "会议日期",
  effective: "生效日期",
  reason: "理由",
  planned: "计划日期",
  actual: "实际日期",
  status: "进度状态",
};
function Lines({ source: r }: { source: Original }) {
  return (
    <div>
      <strong>
        {r.path} · {r.key} · 行 {r.first}–{r.last}
      </strong>
      <pre style={{ whiteSpace: "pre-wrap" }}>
        {r.text
          .trimEnd()
          .split(/\r\n?|\n/)
          .map((line, i) => r.first + i + "　" + line)
          .join("\n")}
      </pre>
    </div>
  );
}
export default function Review({ base }: { base: string }) {
  const [open, toggle] = useState(false);
  const [rows, list] = useState<Candidate[]>([]);
  const [message, notify] = useState("");
  const generation = useRef(0);
  async function reload() {
    const id = ++generation.current;
    try {
      const result = await api<Candidate[]>(base + "/candidates");
      if (id === generation.current) list(result);
    } catch {
      if (id === generation.current) {
        list([]);
        notify("请重新核对项目权限。");
      }
    }
  }
  useEffect(() => {
    if (!open) return;
    void reload();
    const timer = setInterval(() => void reload(), 5000);
    return () => {
      clearInterval(timer);
      generation.current++;
    };
  }, [open, base]);
  async function save(r: Candidate, form: HTMLFormElement, action: string) {
    const data = new FormData(form),
      values: Record<string, string> = {},
      lines: Record<string, number> = {};
    for (const k of r.fields) {
      const v = String(data.get(k) ?? "").trim();
      if (v) {
        values[k] = v;
        lines[k] = Number(data.get("line-" + k));
      }
    }
    try {
      await api(base + "/candidates/" + r.id, {
        values,
        lines,
        reason: data.get("comment"),
        action,
      });
      notify("已记录审核结果。");
      await reload();
    } catch (e) {
      notify(
        e === 422
          ? "字段缺少直接原文，请检查内容和行号。"
          : "版本或权限已变化，请重新加载。",
      );
      if (e !== 422) await reload();
    }
  }
  return (
    <details onToggle={(e) => toggle(e.currentTarget.open)}>
      <summary>提取审核</summary>
      <p>逐项引用原句，留空表示资料未说明。待审核的内容不会作为已确认事实。</p>
      <button onClick={() => void reload()}>刷新候选</button>
      <p role="status">{message}</p>
      {open && !rows.length && <p>暂无可见候选。</p>}
      {open &&
        rows.map((r) => (
          <article key={r.id}>
            <h4>
              {labels[r.kind]} · {labels[r.state]}
            </h4>
            {r.diff && <pre style={{ whiteSpace: "pre-wrap" }}>{r.diff}</pre>}
            <Lines source={r.original} />
            {r.extra.map((v, i) => (
              <Lines key={i} source={v} />
            ))}
            {r.reason && (
              <p>
                审核人 {r.actor} · {r.time} UTC · {r.reason}
              </p>
            )}
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void save(
                  r,
                  e.currentTarget,
                  (
                    (e.nativeEvent as SubmitEvent)
                      .submitter as HTMLButtonElement | null
                  )?.value ?? "hold",
                );
              }}
            >
              <fieldset disabled={r.blocked || r.state === "approved"}>
                {r.fields.map((k) => (
                  <div className="tools" key={k}>
                    <label>
                      {labels[k]}
                      <input name={k} defaultValue={r.values[k] ?? ""} />
                    </label>
                    <label>
                      {labels[k]}所在行
                      <input
                        name={"line-" + k}
                        type="number"
                        min={1}
                        defaultValue={r.proof[k]?.first ?? r.original.first}
                      />
                    </label>
                  </div>
                ))}
                {r.state !== "approved" && (
                  <>
                    <label>
                      审核理由
                      <input name="comment" required maxLength={500} />
                    </label>
                    <button value="hold">留待核实</button>
                    <button value="returned">退回候选</button>
                    {r.kind !== "note" && (
                      <button className="primary" value="approved">
                        批准候选
                      </button>
                    )}
                  </>
                )}
              </fieldset>
            </form>
          </article>
        ))}
    </details>
  );
}
