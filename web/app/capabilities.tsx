export type FileCapabilities = {
  level: string;
  search: boolean;
  lines: boolean;
  symbols: boolean;
  relations: string[];
};
export const relations: Record<string, string> = {
  uncertain: "待核实",
  import: "导入",
  reference: "引用",
  call: "调用",
  model: "模型",
  route: "路由",
};
const labels: Record<string, string> = {
  unsupported: "不支持",
  text: "文本索引",
  structured: "结构化索引",
  relations: "关系分析",
};
export function Capabilities({ value: v }: { value: FileCapabilities }) {
  return (
    <small>
      {[
        labels[v.level],
        v.search && "全文搜索",
        v.lines && "按行引用",
        v.symbols && "符号定位",
        ...v.relations.map((k) => relations[k]),
      ]
        .filter(Boolean)
        .join(" · ")}
    </small>
  );
}
