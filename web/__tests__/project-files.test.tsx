import { classify } from "../app/project-files";

test("99 分类覆盖混合目录的每个文件", () => {
  const names = [
    "a.py",
    "b.js",
    "c.ts",
    "d.tsx",
    "README",
    "说明.md",
    "pyproject.toml",
    "Dockerfile",
    "x.bin",
    "other.xyz",
  ];
  expect(names.map((name) => classify(name))).toEqual([
    "python",
    "javascript",
    "typescript",
    "tsx",
    "document",
    "document",
    "dependency",
    "deployment",
    "unsupported",
    "unsupported",
  ]);
});

import { selectFiles } from "../app/project-files";
test("100 上传清单不带受限文件", () => {
  const paths = [
    ...[
      "a/.git/config",
      "a/.svn/secret.py",
      "a/node_modules/b.js",
      "a/dist/x.js",
      "a/build/x.ts",
      "a/__pycache__/x.py",
      "a/.venv/x.py",
      "a/.env",
      "a/.ENV.local",
      "a/id_ed25519",
      "a/secret.key",
      "a/auth.pem",
      "a/credentials.json",
      "a/.aws/credentials",
      "a/secrets.py",
      "a/service-account.json",
    ],
    "src/service/login.py",
  ];
  const files = paths.map((path) =>
    Object.defineProperty(
      new File(["data"], path.split("/").pop()!),
      "webkitRelativePath",
      { value: "root/" + path },
    ),
  );
  const items = selectFiles(files);
  expect(items.filter((x) => x.file).map((x) => x.path)).toEqual([
    "src/service/login.py",
  ]);
  expect(items.filter((x) => x.reason)).toHaveLength(paths.length - 1);
});

test("101 规范化后重复或越界即停止", () => {
  const choose = (paths: string[]) =>
    selectFiles(
      paths.map((p) =>
        Object.defineProperty(
          new File(["data"], "a.py"),
          "webkitRelativePath",
          { value: "root/" + p },
        ),
      ),
    );
  expect(choose(["文件\\A.py", "文件/a.py"]).map((i) => i.path)).toEqual([
    "文件/A.py",
    "文件/a.py",
  ]);
  for (const bad of [
    ["../a.py"],
    ["a/../x"],
    ["C:\\a.py"],
    ["é.py", "e\u0301.py"],
    ["a.py", "a.py/b.py"],
  ])
    expect(() => choose(bad)).toThrow();
});

import { checkSizes } from "../app/project-files";
test("102 预先提示超出哪一项限制", () => {
  const size = 2097152;
  expect(() => checkSizes(Array(16).fill(size))).not.toThrow();
  expect(() => checkSizes(Array(1000).fill(1))).not.toThrow();
  expect(() => checkSizes([size + 1])).toThrow("file_size");
  expect(() => checkSizes(Array(1001).fill(1))).toThrow("file_count");
  expect(() => checkSizes([...Array(16).fill(size), 1])).toThrow("total_size");
});

test("103 根目录本身受限", () => {
  const input = Object.defineProperty(
    new File(["x"], "x.py"),
    "webkitRelativePath",
    { value: ".ssh/x.py" },
  );
  expect(selectFiles([input])[0].file).toBeUndefined();
});
