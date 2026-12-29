import { Capabilities, type FileCapabilities } from "./capabilities";
import { fileLabels, reasonLabels, type LocalEntry } from "./project-files";

const changeLabels = {
  new: "新增",
  modified: "修改",
  unchanged: "未变",
  excluded: "排除",
  failed: "读取失败",
};

type StagedFile = {
  path: string;
  category: string;
  capabilities: FileCapabilities;
  size: number | null;
  digest: string | null;
  line?: number;
  reason: string | null;
  change: keyof typeof changeLabels;
  retained: boolean;
};
export type Stage = {
  id: string;
  items: StagedFile[];
  state: "preview";
  missing: string[];
  complete: boolean;
  token: string;
};
export type Decision = "keep" | "remove";

export default function ImportPreview({
  stage,
  excluded,
  decisions,
  locked,
  decide,
}: {
  stage: Stage;
  excluded: LocalEntry[];
  decisions: Map<string, Decision>;
  locked: boolean;
  decide: (path: string, value: string) => void;
}) {
  const rows = Object.groupBy(stage.items, (f) => f.change);
  const received = new Set(stage.items.map((f) => f.path));
  const local = excluded.filter((f) => !received.has(f.path));
  const localPaths = new Set(local.map((f) => f.path));
  const pending = stage.missing.filter((p) => !decisions.has(p));
  const leaving = stage.missing.filter((p) => decisions.get(p) === "remove");
  return (
    <>
      <h3>项目变更预览</h3>
      <p>
        新增 {rows.new?.length ?? 0} · 修改 {rows.modified?.length ?? 0} · 未变{" "}
        {rows.unchanged?.length ?? 0} · 缺失 {stage.missing.length} · 排除{" "}
        {(rows.excluded?.length ?? 0) + local.length} · 读取失败{" "}
        {rows.failed?.length ?? 0}
      </p>
      {!stage.complete && (
        <p role="alert">清单不完整，请检查读取失败的文件并重新选择。</p>
      )}
      <ul className="results" aria-label="暂存清单">
        {stage.items.map((f) => (
          <li key={f.path}>
            <span className="break-all">{f.path}</span>
            <strong className={f.reason ? "issue" : ""}>
              {changeLabels[f.change]}
              {f.change !== "failed" && (
                <>
                  {" "}
                  ·{" "}
                  {f.reason
                    ? reasonLabels[f.reason] || "已排除"
                    : fileLabels[f.category]}
                </>
              )}
              {f.reason && f.line != null && <> · 第 {f.line} 行</>}
            </strong>
            {!f.reason && (
              <>
                预计 <Capabilities value={f.capabilities} />
                （解析结果以候选目录为准）
              </>
            )}
            {f.retained && <small>保留原版本</small>}
            {f.size != null && <small>{f.size.toLocaleString()} B</small>}
            {!f.reason && f.digest && (
              <small className="w-full break-all">SHA-256 {f.digest}</small>
            )}
          </li>
        ))}
        {local.map((f) => (
          <li key={f.path}>
            <span className="break-all">{f.path}</span>
            <strong className="issue">
              排除 · {reasonLabels[f.reason!] || "不支持"}
            </strong>
            <small>仅本地，未上传</small>
          </li>
        ))}
      </ul>
      {stage.missing.length > 0 && (
        <>
          <h3>缺失文件</h3>
          <p>
            逐项选择是否保留原版本。只有确认移除的文件才会在发布后退出检索。
          </p>
          <ul className="results" aria-label="缺失文件">
            {stage.missing.map((path) => (
              <li key={path}>
                <span className="break-all">{path}</span>
                {localPaths.has(path) && <small>本次已在本地排除</small>}
                <select
                  aria-label={"处理 " + path}
                  disabled={locked}
                  value={decisions.get(path) || ""}
                  onChange={(e) => decide(path, e.target.value)}
                  style={{ width: "auto", marginTop: 0 }}
                >
                  <option value="">请选择处理方式</option>
                  <option value="keep">保留原版本</option>
                  <option value="remove">确认移除</option>
                </select>
              </li>
            ))}
          </ul>
          {pending.length > 0 && (
            <p>还有 {pending.length} 个缺失文件待处理。</p>
          )}
        </>
      )}
      <section aria-label="将退出当前检索">
        <h3>将退出当前检索 · {leaving.length}</h3>
        {leaving.length > 0 ? (
          <ul className="results">
            {leaving.map((path) => (
              <li key={path} className="break-all">
                {path}
              </li>
            ))}
          </ul>
        ) : (
          <p>尚未选择要移除的文件。</p>
        )}
      </section>
    </>
  );
}
