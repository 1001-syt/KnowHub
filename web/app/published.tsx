import { useEffect, useState, useRef } from "react";
import { api } from "./client";
import Technology, { type Stack } from "./technology";
import { CandidateTree, type Tree } from "./candidate";

type Item = {
  name: string;
  source_id: number;
  snapshot_id: string;
  tree: Tree;
  stack: Stack;
};
export default function Published({ pid }: { pid: number }) {
  const [selection, choose] = useState<number>();
  const [items, set] = useState<Item[]>([]);
  useEffect(() => {
    let active = true,
      timer: number | undefined,
      seq = 0;
    async function load() {
      const run = ++seq;
      window.clearTimeout(timer);
      const next = await api<Item[]>("/projects/" + pid + "/code").catch(
        () => [],
      );
      if (active && run === seq) {
        set(next);
        timer = window.setTimeout(load, 4000);
      }
    }
    void load();
    window.addEventListener("kh-published", load);
    return () => {
      active = false;
      window.clearTimeout(timer);
      window.removeEventListener("kh-published", load);
    };
  }, [pid]);
  const scope = items.flatMap((item) =>
    item.tree.entries.flatMap((e) =>
      e.type === "file" && e.version_id === selection
        ? [{ ...e, source_id: item.source_id }]
        : [],
    ),
  )[0];
  if (!items.length) return null;
  return (
    <section className="guide" aria-label="已发布项目">
      <h2>项目源码与技术栈</h2>
      {scope && (
        <p>
          当前文件 · {scope.path}{" "}
          <button className="quiet" onClick={() => choose(undefined)}>
            全部文件
          </button>
        </p>
      )}
      <Search
        scope={scope}
        key={
          items.map((i) => i.snapshot_id).join(",") + ":" + scope?.version_id
        }
        pid={pid}
        items={items}
      />
      {items.map((item) => (
        <section key={item.snapshot_id} className="my-3">
          <h3>{item.name}</h3>
          <CandidateTree
            choose={choose}
            published
            tree={item.tree}
            total={item.tree.entries.filter((e) => e.type === "file").length}
          />
          <Technology stack={item.stack} />
        </section>
      ))}
    </section>
  );
}

type Hit = {
  name: string;
  path: string;
  symbol: string;
  snapshot_id: string;
  version_id: number;
  first: number;
  last: number;
};
type Selected = Extract<Tree["entries"][number], { type: "file" }> & {
  source_id: number;
};
function Search({
  pid,
  items,
  scope,
}: {
  pid: number;
  items: Item[];
  scope?: Selected;
}) {
  const caps = scope
    ? [scope.capabilities]
    : items.flatMap((item) =>
        item.tree.entries.flatMap((e) =>
          e.type === "file" ? [e.capabilities] : [],
        ),
      );
  const types = new Set(caps.flatMap((c) => c.relations));
  const filter = scope ? "&version_id=" + scope.version_id : "";
  const base = "/projects/" + pid + "/code";
  const [hits, show] = useState<Hit[]>([]);
  const [excerpt, set] = useState<Hit & { text: string }>();
  const [error, fail] = useState("");
  const [relation, selectRelation] = useState("");
  const [exact, toggle] = useState(false);
  const seq = useRef(0);
  async function search(form: FormData) {
    const run = ++seq.current;
    set(undefined);
    fail("");
    show([]);
    const q = String(form.get("q")).trim();
    if (!q && !relation) return;
    const query = new URLSearchParams({ name: q });
    for (const key of ["source_id", "path", "owner"]) {
      const value = form.get(key);
      if (value) query.set(key, String(value));
    }
    if (scope) {
      query.set("source_id", String(scope.source_id));
      query.set("path", scope.path);
    }
    try {
      const rows = relation
        ? await api<Hit[]>(
            base +
              "/relations?" +
              new URLSearchParams({ kind: relation, q }) +
              filter,
          )
        : exact
          ? await api<Hit[]>(base + "/definitions?" + query)
          : (
              await api<{ hits: Hit[] }>(
                base + "/search?q=" + encodeURIComponent(q) + filter,
              )
            ).hits;
      if (run !== seq.current) return;
      show(rows);
      if (!rows.length) fail("可读文件中没有匹配结果。");
    } catch {
      if (run === seq.current) fail("查询失败，请刷新后重试。");
    }
  }
  async function open(hit: Hit, first = hit.first) {
    const run = ++seq.current;
    fail("");
    set(undefined);
    const { version_id, snapshot_id } = hit;
    const last = Math.min(hit.last, first + 59);
    try {
      const row = await api<{ text: string }>(base + "/read", {
        version_id,
        snapshot_id,
        first,
        last,
      });
      if (seq.current === run) set({ ...hit, ...row, first, last: hit.last });
    } catch (e) {
      if (seq.current === run)
        fail(
          e === 422
            ? "行段超出单次读取上限。"
            : "文件或权限已变化，请重新查询。",
        );
    }
  }
  return (
    <>
      <form
        className="tools"
        onSubmit={(e) => {
          e.preventDefault();
          void search(new FormData(e.currentTarget));
        }}
      >
        <input
          aria-label="搜索源码"
          name="q"
          maxLength={256}
          placeholder={
            relation
              ? "路径或名称，可留空"
              : exact
                ? "完整符号名"
                : "输入问题或函数名"
          }
          required={!relation}
        />
        {types.size > 0 && (
          <select
            aria-label="查询关系"
            value={relation}
            onChange={(e) => {
              selectRelation(e.target.value);
              toggle(false);
              show([]);
              set(undefined);
              fail("");
              seq.current++;
            }}
          >
            <option value="">源码搜索</option>
            {types.has("reference") && (
              <option value="reference">符号引用</option>
            )}
            {types.has("import") && <option value="import">模块依赖</option>}
            {types.has("call") && <option value="call">调用路径</option>}
            {types.has("route") && <option value="route">API 路由</option>}
            {types.has("model") && <option value="model">数据库模型</option>}
            {types.has("uncertain") && (
              <option value="uncertain">待核实调用</option>
            )}
          </select>
        )}
        {!relation && caps.some((c) => c.symbols) && (
          <label>
            <input
              type="checkbox"
              checked={exact}
              onChange={(e) => toggle(e.target.checked)}
            />
            精确定位
          </label>
        )}
        {exact && !scope && (
          <>
            <select name="source_id" aria-label="限定来源">
              <option value="">全部可读来源</option>
              {items.map((i) => (
                <option key={i.source_id} value={i.source_id}>
                  {i.name}
                </option>
              ))}
            </select>
            <input name="path" placeholder="相对路径" aria-label="限定文件" />
            <input name="owner" placeholder="所属类" aria-label="限定所属类" />
          </>
        )}
        <button>查找源码</button>
      </form>
      {relation && (
        <p>
          静态分析仅列出已收录的位置，最多 100
          条。调用路径最多五层。点击行号查看源码。
        </p>
      )}
      {error && <p role="status">{error}</p>}
      <ul className="results">
        {hits.map((hit, i) => (
          <li key={i}>
            <button className="quiet break-all" onClick={() => open(hit)}>
              {hit.name} · {hit.path} {hit.symbol} · 第 {hit.first}–{hit.last}{" "}
              行
            </button>
          </li>
        ))}
      </ul>
      {excerpt && (
        <section aria-label="源码原文">
          <strong className="break-all">
            {excerpt.path} · 第 {excerpt.first}–
            {Math.min(excerpt.last, excerpt.first + 59)} 行
          </strong>
          <pre className="sourceExcerpt">{excerpt.text}</pre>
          {excerpt.last >= excerpt.first + 60 && (
            <button onClick={() => open(excerpt, excerpt.first + 60)}>
              继续阅读
            </button>
          )}
          <button className="quiet" onClick={() => set(undefined)}>
            收起源码
          </button>
        </section>
      )}
    </>
  );
}
