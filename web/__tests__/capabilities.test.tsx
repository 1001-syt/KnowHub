import { render, screen } from "@testing-library/react";
import { Capabilities } from "../app/capabilities";

test("202 按服务返回区分四级能力，导入不等于调用", () => {
  for (const [level, label] of Object.entries({
    unsupported: "不支持",
    text: "文本索引",
    structured: "结构化索引",
    relations: "关系分析",
  })) {
    const supported = level !== "unsupported";
    render(
      <Capabilities
        value={{
          level,
          search: supported,
          lines: supported,
          symbols: level === "structured",
          relations: level === "relations" ? ["import"] : [],
        }}
      />,
    );
    expect(screen.getByText(new RegExp(label))).toBeTruthy();
  }
  expect(screen.getByText(/导入/)).toBeTruthy();
  expect(screen.queryByText(/调用/)).toBeNull();
});
