import { useState } from "react";

type Fact = {
  path: string;
  version_id: number;
  line: number;
  ecosystem: string;
} & (
  | {
      kind: "declared" | "locked";
      name: string;
      version: string;
      group: string;
      package?: string;
    }
  | { kind: "entry" | "reference"; name: string; package?: string }
  | {
      kind: "service";
      name: string;
      image: string | null;
      image_line: number | null;
    }
  | { kind: "route"; name: string; target: string | null; target_line: number }
  | { kind: "issue"; code: string }
);

export type Stack = {
  declarations: Fact[];
  references: Fact[];
  unresolved?: Fact[];
  deployments: Fact[];
  issues: Fact[];
};

const groups = new Map([
  ["runtime", "运行依赖"],
  ["dev", "开发依赖"],
  ["peer", "对等依赖"],
  ["optional", "可选依赖"],
  ["unknown", "分组未知"],
]);

function description(row: Fact) {
  switch (row.kind) {
    case "service":
      return row.name + " · 镜像" + (row.image ? " " + row.image : "未知");
    case "route":
      return row.name + " → " + (row.target ?? "未知");
    case "issue":
      return row.code === "unsupported_manifest"
        ? "暂不支持此写法"
        : "无法解析此处配置";
    case "reference":
      return (
        (row.ecosystem === "unresolved"
          ? "未定位 · "
          : row.ecosystem === "external"
            ? "外部导入 · "
            : "本地依赖 · ") + row.name
      );
    case "entry":
      return [row.package, "入口 " + row.name].filter(Boolean).join(" · ");
    default:
      return [
        row.package,
        row.name + " " + (row.version || "未指定版本"),
        row.kind === "locked" ? "锁定版本" : "声明版本",
        groups.get(row.group) ?? row.group,
      ]
        .filter(Boolean)
        .join(" · ");
  }
}

function Records({ rows }: { rows: Fact[] }) {
  const [limit, setLimit] = useState(80);
  if (!rows.length) return <p>未发现相关记录。</p>;
  return (
    <>
      <ul className="results">
        {rows.slice(0, limit).map((r, i) => (
          <li key={i}>
            <strong className="min-w-0 break-all">{description(r)}</strong>
            <small className="min-w-0 break-all">
              {r.path} · 第 {r.line} 行
              {r.kind === "service" &&
                r.image_line &&
                r.image_line !== r.line &&
                " · 镜像第 " + r.image_line + " 行"}
              {r.kind === "route" && " · 目标第 " + r.target_line + " 行"}
              {" · 版本 #" + r.version_id}
            </small>
          </li>
        ))}
      </ul>
      {rows.length > limit && (
        <button className="quiet" onClick={() => setLimit((n) => n + 80)}>
          显示更多（剩余 {rows.length - limit}）
        </button>
      )}
    </>
  );
}

export default function Technology({ stack }: { stack: Stack }) {
  const [file, setFile] = useState("");
  const paths = [...new Set(stack.declarations.map((r) => r.path))];
  return (
    <section className="sourcePolicy my-3" aria-label="技术栈证据">
      <h3>技术栈证据</h3>
      <section aria-label="技术声明" className="mt-3">
        <h4 className="font-semibold">技术声明</h4>
        {paths.length > 0 && (
          <label className="flex-wrap">
            按清单筛选
            <select
              className="max-w-full min-w-0"
              aria-label="按清单筛选"
              value={file}
              onChange={(e) => setFile(e.target.value)}
            >
              <option value="">全部清单</option>
              {paths.map((path) => (
                <option key={path} value={path}>
                  {path}
                </option>
              ))}
            </select>
          </label>
        )}
        <Records
          key={file}
          rows={stack.declarations.filter((r) => !file || r.path === file)}
        />
      </section>
      <section aria-label="源码引用" className="mt-3">
        <h4 className="font-semibold">源码引用</h4>
        {stack.references.length ? (
          <Records rows={stack.references} />
        ) : (
          <p>未找到可确认的静态导入。</p>
        )}
      </section>
      {!!stack.unresolved?.length && (
        <section aria-label="未解析导入">
          <h4>未解析导入</h4>
          <Records rows={stack.unresolved} />
        </section>
      )}
      <section aria-label="部署配置" className="mt-3">
        <h4 className="font-semibold">部署配置</h4>
        <p>配置仅说明预期部署方式，服务运行状态尚未验证。</p>
        <Records rows={stack.deployments} />
      </section>
      {stack.issues.length > 0 && (
        <section aria-label="解析提示" className="mt-3">
          <h4 className="font-semibold">解析提示</h4>
          <Records rows={stack.issues} />
        </section>
      )}
    </section>
  );
}
