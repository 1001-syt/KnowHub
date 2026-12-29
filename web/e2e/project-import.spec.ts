import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { expect, test, type Page } from "@playwright/test";
import { cp, mkdir, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";

test.skip(!process.env.KH_DOCUMENT_TEST);

async function enter(page: Page) {
  await page.goto(process.env.KH_WEB_ORIGIN!);
  await page.getByLabel("账号", { exact: true }).fill("editor");
  await page
    .getByLabel("密码", { exact: true })
    .fill(process.env.KH_DEMO_PASSWORD!);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await page.getByRole("button", { name: /资料演示/ }).click();
  await expect(page.getByLabel("选择文件夹", { exact: true })).toBeEnabled();
}

test("98 目录预览只去一层根目录，取消不上传", async ({ page }) => {
  await enter(page);
  const folder = test.info().outputPath("港口");
  await mkdir(join(folder, "港口", "服务"), { recursive: true });
  await writeFile(join(folder, "港口", "服务", "站点.py"), "x=1");
  await writeFile(join(folder, "main.py"), "pass");
  const sent: string[] = [];
  page.on("request", (r) => {
    if (r.method() === "POST") sent.push(r.url());
  });
  await expect(page.getByText("追加文档", { exact: true })).toBeVisible();
  const panel = page.getByRole("region", { name: "导入项目" });
  await panel.getByLabel("选择项目目录").setInputFiles(folder);
  await expect(
    panel.getByText("港口/服务/站点.py", { exact: true }),
  ).toBeVisible();
  await expect(panel.getByText("main.py", { exact: true })).toBeVisible();
  await expect(panel).toContainText("2 个文件 · 7 B");
  await panel.getByRole("button", { name: "取消选择" }).click();
  await expect(panel).not.toContainText("站点.py");
  expect(sent).toEqual([]);
});

test("103 负责人选择来源后只暂存允许的文件，并核对内容摘要", async ({
  page,
}) => {
  await enter(page);
  await page.getByRole("button", { name: "源码来源" }).click();
  await page.getByLabel("来源名称").fill("港口目录103");
  const created = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url().endsWith("/sources"),
  );
  await page.getByRole("button", { name: "添加来源" }).click();
  const source = await created;
  expect(source.status()).toBe(201);
  const sid = (await source.json()).id;
  const url = source.url() + "/" + sid + "/stages";
  const folder = test.info().outputPath("港口");
  await mkdir(join(folder, "src", "node_modules"), { recursive: true });
  const content = "print(103)\n";
  await writeFile(join(folder, "src", "入口.py"), content);
  for (const path of [".env.private", "node_modules/hide.js", "private.bin"])
    await writeFile(join(folder, "src", path), "DO-NOT-SEND-103");
  const panel = page.getByRole("region", { name: "导入项目" });
  await panel.getByLabel("选择项目目录").setInputFiles(folder);
  const upload = panel.getByRole("button", { name: "上传暂存" });
  await expect(upload).toBeDisabled();
  await panel.getByLabel("导入来源").selectOption(String(sid));
  await page.evaluate(() => {
    const original = window.fetch;
    window.fetch = async (input, init) => {
      if (init?.body instanceof FormData) {
        const request = new Request(input, init);
        Reflect.set(window, "sentForm", await request.clone().text());
        return original(request);
      }
      return original(input, init);
    };
  });
  const staged = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url() === url,
  );
  await upload.click();
  const response = await staged;
  expect(response.status()).toBe(201);
  const sent = await page.evaluate(
    () => Reflect.get(window, "sentForm") as string,
  );
  expect(sent).toContain('["src/入口.py"]');
  expect(
    /\.env\.private|node_modules|hide\.js|private\.bin|DO-NOT-SEND-103/.test(
      sent,
    ),
  ).toBe(false);
  const digest = createHash("sha256").update(content).digest("hex");
  expect(await response.json()).toMatchObject({
    state: "preview",
    items: [{ path: "src/入口.py", size: Buffer.byteLength(content), digest }],
  });
  await expect(panel).toContainText("尚未发布");
  await expect(panel).toContainText(digest);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(() => document.body.scrollWidth),
  ).toBeLessThanOrEqual(390);
});

test("104 ZIP 预检拒绝损坏归档，默认保留目录并可指定一层根目录", async ({
  page,
}) => {
  const python = resolve(
    "..",
    ".venv",
    process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
  );
  const archive = execFileSync(python, [
    "-I",
    "-c",
    [
      "import io, sys, zipfile",
      "data = io.BytesIO()",
      "with zipfile.ZipFile(data, 'w', zipfile.ZIP_DEFLATED) as bundle:",
      "    bundle.writestr('harbor/src/main.py', b'print(104)')",
      "sys.stdout.buffer.write(data.getvalue())",
    ].join("\n"),
  ]);
  await enter(page);
  await page.getByRole("button", { name: "源码来源" }).click();
  await page.getByLabel("来源名称").fill("港口归档104");
  await page.getByLabel("来源类型").selectOption("zip");
  const created = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url().endsWith("/sources"),
  );
  await page.getByRole("button", { name: "添加来源" }).click();
  const source = await created;
  expect(source.status()).toBe(201);
  const sid = (await source.json()).id;
  const url = source.url() + "/" + sid + "/stages";
  const panel = page.getByRole("region", { name: "导入项目" });
  const root = panel.getByLabel("去掉一层根目录");
  const upload = panel.getByRole("button", { name: "上传暂存" });
  async function stage(buffer: Buffer, prefix = "") {
    await panel.getByLabel("选择 ZIP").setInputFiles({
      name: "港口.zip",
      mimeType: "application/zip",
      buffer,
    });
    await expect(panel).not.toContainText("尚未发布");
    await expect(upload).toBeDisabled();
    await expect(root).toHaveValue("");
    if (prefix) await root.fill(prefix);
    await panel.getByLabel("导入来源").selectOption(String(sid));
    const reply = page.waitForResponse(
      (r) => r.request().method() === "POST" && r.url() === url,
    );
    await upload.click();
    return reply;
  }
  const damaged = await stage(Buffer.from("incomplete"), "harbor");
  expect(damaged.status()).toBe(422);
  await expect(panel.getByRole("alert")).toContainText("ZIP");
  for (const prefix of ["", "harbor"]) {
    const response = await stage(archive, prefix);
    expect(response.status()).toBe(201);
    const path = prefix ? "src/main.py" : "harbor/src/main.py";
    await expect(panel.getByText(path, { exact: true })).toBeVisible();
    await expect(panel).toContainText("尚未发布");
  }
});

test("105 敏感内容只显示脱敏原因和行号，正常文件仍可用", async ({ page }) => {
  await enter(page);
  await page.getByRole("button", { name: "源码来源" }).click();
  await page.getByLabel("来源名称").fill("港口排查105");
  const created = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url().endsWith("/sources"),
  );
  await page.getByRole("button", { name: "添加来源" }).click();
  const source = await created;
  expect(source.status()).toBe(201);
  const sid = (await source.json()).id;
  const url = source.url() + "/" + sid + "/stages";
  const folder = test.info().outputPath("港口");
  await mkdir(folder, { recursive: true });
  const marker = "KH-FAKE-105-ONLY";
  const normal = "print(105)\n";
  await writeFile(join(folder, "main.py"), normal);
  await writeFile(
    join(folder, "config.py"),
    'x=1\npassword = "' + marker + '"\n',
  );
  const panel = page.getByRole("region", { name: "导入项目" });
  await panel.getByLabel("选择项目目录").setInputFiles(folder);
  await panel.getByLabel("导入来源").selectOption(String(sid));
  const staged = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url() === url,
  );
  await panel.getByRole("button", { name: "上传暂存" }).click();
  const response = await staged;
  expect(response.status()).toBe(201);
  expect((await response.text()).includes(marker)).toBe(false);
  const digest = createHash("sha256").update(normal).digest("hex");
  expect((await response.json()).items).toEqual(
    expect.arrayContaining([
      expect.objectContaining({
        path: "config.py",
        reason: "password",
        line: 2,
        digest: null,
      }),
      expect.objectContaining({ path: "main.py", digest }),
    ]),
  );
  const list = panel.getByRole("list", { name: "暂存清单" });
  const isolated = list.getByRole("listitem").filter({ hasText: "config.py" });
  await expect(isolated).toContainText("疑似口令");
  await expect(isolated).toContainText("第 2 行");
  await expect(isolated).not.toContainText("SHA-256");
  await expect(
    list.getByRole("listitem").filter({ hasText: "main.py" }),
  ).toContainText(digest);
  expect((await page.content()).includes(marker)).toBe(false);
});

async function previewHarbor(page: Page, folder: string) {
  const panel = page.getByRole("region", { name: "导入项目" });
  const directory = panel.getByLabel("选择项目目录");
  await expect(directory).toBeEnabled();
  const loaded = page.waitForResponse(
    (response) =>
      response.request().method() === "GET" &&
      /\/api\/projects\/\d+\/sources$/.test(response.url()),
  );
  await directory.setInputFiles(folder);
  expect((await loaded).status()).toBe(200);
  const source = panel.getByLabel("导入来源");
  const option = source.getByRole("option", { name: /港口对照 v1/ });
  await expect(option).toHaveCount(1);
  await source.selectOption((await option.getAttribute("value"))!);
  await panel.getByRole("button", { name: "上传暂存" }).click();
  await expect(panel).toContainText("尚未发布");
  return panel;
}

const harborV2 = resolve(
  "..",
  "tests",
  "fixtures",
  "source-projects",
  "harbor",
  "v2",
);

test("106 港口两版逐项对比，分别选择保留和移除并核对退出检索的路径", async ({
  page,
}) => {
  await enter(page);
  const panel = await previewHarbor(page, harborV2);
  await expect(panel).toContainText(
    "新增 1 · 修改 1 · 未变 1 · 缺失 2 · 排除 0 · 读取失败 0",
  );
  const rows = panel
    .getByRole("list", { name: "暂存清单" })
    .getByRole("listitem");
  for (const [path, label] of [
    ["src/调度/站点.py", "新增"],
    ["src/auth/session.py", "修改"],
    ["src/clock.py", "未变"],
  ])
    await expect(rows.filter({ hasText: path })).toContainText(label);
  const old = panel.getByLabel("处理 src/legacy.py");
  const moved = panel.getByLabel("处理 src/服务/站点.py");
  await expect(old).toHaveValue("");
  await expect(moved).toHaveValue("");
  await old.selectOption("keep");
  await expect(panel).toContainText("还有 1 个缺失文件待处理");
  await moved.selectOption("remove");
  const leaving = panel.getByRole("region", { name: "将退出当前检索" });
  await expect(leaving).toContainText("src/服务/站点.py");
  await expect(leaving).not.toContainText("src/legacy.py");
  await moved.selectOption("keep");
  await expect(leaving).not.toContainText("src/服务/站点.py");
});

test("106 本地排除、读取失败和真正缺失分别标记", async ({ page }) => {
  await enter(page);
  const folder = test.info().outputPath("港口");
  await cp(harborV2, folder, { recursive: true });
  await writeFile(join(folder, ".env"), "test-only");
  await page.evaluate(() => {
    const read = File.prototype.arrayBuffer;
    File.prototype.arrayBuffer = function () {
      if (this.name === "clock.py")
        return Promise.reject(
          new DOMException("Read failed", "NotReadableError"),
        );
      return read.call(this);
    };
  });
  const panel = await previewHarbor(page, folder);
  await expect(panel).toContainText(
    "新增 1 · 修改 1 · 未变 0 · 缺失 2 · 排除 1 · 读取失败 1",
  );
  const rows = panel
    .getByRole("list", { name: "暂存清单" })
    .getByRole("listitem");
  const failed = rows.filter({ hasText: "src/clock.py" });
  await expect(failed).toContainText("读取失败");
  await expect(failed).toContainText("保留原版本");
  await expect(rows.filter({ hasText: ".env" })).toContainText("仅本地");
  await expect(panel.getByLabel("处理 src/clock.py")).toHaveCount(0);
  await expect(panel).toContainText("清单不完整");
  await expect(
    panel.getByRole("button", { name: "确认替换范围" }),
  ).toBeDisabled();
});

test("107 缺失项处理完毕并勾选整套替换后才能确认，选择改变须重新核对", async ({
  page,
}) => {
  await enter(page);
  const opened = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url().endsWith("/stages"),
  );
  const panel = await previewHarbor(page, harborV2);
  const preview = await opened;
  const { id, token } = await preview.json();
  const url = preview.url() + "/" + id + "/confirm";
  const checked = panel.getByRole("checkbox", { name: /整套替换/ });
  const confirm = panel.getByRole("button", { name: "确认替换范围" });
  const old = panel.getByLabel("处理 src/legacy.py");
  const moved = panel.getByLabel("处理 src/服务/站点.py");
  await expect(confirm).toBeDisabled();
  await old.selectOption("keep");
  await expect(checked).toBeDisabled();
  await moved.selectOption("keep");
  await expect(confirm).toBeDisabled();
  await checked.check();
  await expect(confirm).toBeEnabled();
  await moved.selectOption("remove");
  await expect(checked).not.toBeChecked();
  await expect(confirm).toBeDisabled();
  await checked.check();
  const sent = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url() === url,
  );
  await confirm.click();
  const reply = await sent;
  expect(reply.status()).toBe(202);
  expect(reply.request().postDataJSON()).toEqual({
    confirmed: true,
    token,
    decisions: { "src/legacy.py": "keep", "src/服务/站点.py": "remove" },
  });
  const result = await reply.json();
  expect(result).toMatchObject({
    state: "pending",
    task_id: expect.any(String),
  });
  await expect(panel).toContainText(result.task_id);
  const progress = panel.getByRole("status", { name: "项目导入进度" });
  await expect(progress).toContainText("候选已就绪，尚未发布", {
    timeout: 20000,
  });
  await expect(progress).toContainText("4/4");
  const current = await page.request.get(
    preview.url() + "/" + id + "/progress",
  );
  expect(current.status()).toBe(200);
  expect(await current.json()).toMatchObject({
    task_id: result.task_id,
    state: "candidate",
    done: 4,
    total: 4,
  });
  const tree = panel.locator("details").filter({ hasText: "候选目录" });
  await tree.locator("summary").click();
  await expect(tree).toContainText("4 个文件");
  await expect(tree).toContainText("语言 · Python 4");
  await expect(tree).toContainText("文件类型 · ");
  const listing = tree.getByRole("list", { name: "候选路径" });
  await expect(listing.getByRole("listitem")).toHaveCount(7);
  for (const path of [
    "src/clock.py",
    "src/legacy.py",
    "src/auth/session.py",
    "src/调度/站点.py",
  ]) {
    await expect(listing.getByText(path, { exact: true })).toHaveCount(1);
  }
  await expect(listing).toContainText("移自 src/服务/站点.py");
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await listing.evaluate((node) => node.scrollWidth <= node.clientWidth),
  ).toBe(true);
  await expect(old).toBeDisabled();
  await expect(moved).toBeDisabled();
  await expect(confirm).toHaveCount(0);
  await expect(panel.getByRole("button", { name: "取消暂存" })).toHaveCount(0);
});

test("107 确认遇到冲突或过期，提示重新预览并阻止重复提交", async ({ page }) => {
  await enter(page);
  for (const status of [409, 410]) {
    const panel = await previewHarbor(page, harborV2);
    await panel.getByLabel("处理 src/legacy.py").selectOption("keep");
    await panel.getByLabel("处理 src/服务/站点.py").selectOption("keep");
    await panel.getByRole("checkbox", { name: /整套替换/ }).check();
    await page.route(
      "**/stages/*/confirm",
      (route) => route.fulfill({ status }),
      { times: 1 },
    );
    const confirm = panel.getByRole("button", { name: "确认替换范围" });
    await confirm.click();
    await expect(panel.getByRole("alert")).toContainText(
      status === 409 ? "重新预览" : "已过期",
    );
    await expect(confirm).toBeDisabled();
  }
});

test("108 取消未确认的暂存后清空预览，旧地址不再可用", async ({ page }) => {
  await enter(page);
  const opened = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url().endsWith("/stages"),
  );
  const panel = await previewHarbor(page, harborV2);
  const preview = await opened;
  const url = preview.url() + "/" + (await preview.json()).id;
  await expect(panel).toContainText("24 小时");
  await panel.getByLabel("处理 src/legacy.py").selectOption("remove");
  const deleted = page.waitForResponse(
    (r) => r.request().method() === "DELETE" && r.url() === url,
  );
  const cancel = panel.getByRole("button", { name: "取消暂存" });
  await cancel.click();
  expect((await deleted).status()).toBe(204);
  await expect(cancel).toHaveCount(0);
  await expect(panel.getByRole("list", { name: "暂存清单" })).toHaveCount(0);
  await expect(panel).not.toContainText("src/legacy.py");
  await expect(panel.getByLabel("选择项目目录")).toBeEnabled();
  expect((await page.request.get(url)).status()).toBe(410);
});

test("111 处理中显示文件数，失败或失去来源权限后停止刷新", async ({ page }) => {
  await enter(page);
  await page.route("**/stages/*/confirm", (route) =>
    route.fulfill({
      status: 202,
      json: { task_id: "sample111", state: "pending" },
    }),
  );
  let calls = 0;
  await page.route("**/stages/*/progress", (route) => {
    calls++;
    if (calls > 2) return route.fulfill({ status: 404 });
    return route.fulfill({
      json: {
        task_id: "sample111",
        state: calls === 1 ? "running" : "failed",
        done: 2,
        total: 4,
      },
    });
  });
  for (const status of ["failed", "revoked"]) {
    const panel = await previewHarbor(page, harborV2);
    await panel.getByLabel("处理 src/legacy.py").selectOption("keep");
    await panel.getByLabel("处理 src/服务/站点.py").selectOption("remove");
    await panel.getByRole("checkbox", { name: /整套替换/ }).check();
    await panel.getByRole("button", { name: "确认替换范围" }).click();
    if (status === "failed") {
      const progress = panel.getByRole("status", { name: "项目导入进度" });
      await expect(progress).toContainText("2/4");
      await expect(progress).toContainText("处理失败");
      await expect(progress).not.toContainText("候选已就绪");
    } else {
      await expect(panel.getByRole("alert")).toContainText("任务已无法访问");
      await expect(panel).not.toContainText("sample111");
      await expect(panel).not.toContainText("src/legacy.py");
    }
  }
  expect(calls).toBe(3);
});

test("116 候选快照按清单核对声明，独立展示源码引用和部署配置", async ({
  page,
}) => {
  await enter(page);
  await page.getByRole("button", { name: "源码来源" }).click();
  await page.getByLabel("来源名称").fill("技术栈样本116");
  const created = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url().endsWith("/sources"),
  );
  await page.getByRole("button", { name: "添加来源" }).click();
  const source = await created;
  expect(source.status()).toBe(201);
  const sid = (await source.json()).id;
  const panel = page.getByRole("region", { name: "导入项目" });
  await panel
    .getByLabel("选择项目目录")
    .setInputFiles(resolve("..", "tests", "fixtures", "stack-sample"));
  await panel.getByLabel("导入来源").selectOption(String(sid));
  await panel.getByRole("button", { name: "上传暂存" }).click();
  const evidence = panel.getByRole("region", { name: "技术栈证据" });
  await panel.getByRole("checkbox", { name: /整套替换/ }).check();
  await expect(evidence).toHaveCount(0);
  await panel.getByRole("button", { name: "确认替换范围" }).click();
  await expect(evidence).toBeVisible({ timeout: 20000 });
  const declared = evidence.getByRole("region", { name: "技术声明" });
  await expect(declared).toContainText("unused-example");
  await expect(declared).toContainText("httpx >=0.27,<1");
  await expect(declared).toContainText("httpx 0.28.1");
  await expect(declared).toContainText("锁定版本");
  await expect(declared).toContainText("开发依赖");
  const filter = declared.getByLabel("按清单筛选");
  await filter.selectOption("apps/admin/package.json");
  await expect(declared).toContainText("@harbor/admin");
  await expect(declared).toContainText("react ~19.0.1");
  await expect(declared).toContainText("apps/admin/package.json · 第 4 行");
  await expect(declared).toContainText("入口 dev");
  await expect(declared).not.toContainText("^18.3.0");
  await filter.selectOption("apps/ui/package.json");
  await expect(declared).toContainText("@harbor/ui");
  await expect(declared).toContainText("react ^18.3.0");
  await expect(declared).toContainText("入口 start");
  await expect(declared).not.toContainText("~19.0.1");
  await expect(
    evidence.getByRole("region", { name: "源码引用" }),
  ).toContainText("外部导入 · httpx");
  const deployed = evidence.getByRole("region", { name: "部署配置" });
  await expect(deployed).toContainText("nginx:1.27");
  await expect(deployed).toContainText("harbor-demo:v1");
  await expect(deployed).toContainText("db · 镜像未知");
  await expect(deployed).toContainText("/api/ → api:8000");
  await expect(deployed).toContainText("deploy/nginx.conf · 第 2 行");
  await expect(deployed).toContainText("目标第 3 行");
  await expect(deployed).not.toContainText(/unused-example|ruff|typescript/);
  await expect(evidence).toContainText("tools/requirements.txt · 第 2 行");
  await expect(evidence).not.toContainText(
    /echo demo|bad-requirement|DB_PASSWORD|DB_TAG/,
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await filter.selectOption("");
  expect(
    await evidence.evaluate((node) =>
      [node, ...node.querySelectorAll("ul")].every(
        (el) => el.scrollWidth <= el.clientWidth,
      ),
    ),
  ).toBe(true);
});

test("125 负责人核对四种解析结果，重导复用并保留局部错误提示", async ({
  page,
}) => {
  await enter(page);
  await page.getByRole("button", { name: "源码来源" }).click();
  await page.getByLabel("来源名称").fill("解析样本125");
  const created = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url().endsWith("/sources"),
  );
  await page.getByRole("button", { name: "添加来源" }).click();
  const sid = (await (await created).json()).id;
  const panel = page.getByRole("region", { name: "导入项目" });
  for (const state of ["本次解析", "复用解析"]) {
    await panel
      .getByLabel("选择项目目录")
      .setInputFiles(resolve("..", "tests", "fixtures", "parser-sample"));
    await panel.getByLabel("导入来源").selectOption(String(sid));
    await panel.getByRole("button", { name: "上传暂存" }).click();
    await panel.getByRole("checkbox", { name: /整套替换/ }).check();
    await panel.getByRole("button", { name: "确认替换范围" }).click();
    await panel.getByText("候选目录 · 4 个文件").click({ timeout: 30000 });
    const files = panel.getByRole("list", { name: "候选路径" });
    await expect(files.getByText(new RegExp(state))).toHaveCount(4);
    await expect(
      files.getByRole("listitem").filter({ hasText: "gate.py" }),
    ).toContainText("2 个定义");
    await expect(
      files.getByRole("listitem").filter({ hasText: "types.ts" }),
    ).toContainText("3 个定义");
    await expect(
      files.getByRole("listitem").filter({ hasText: "partial.js" }),
    ).toContainText("部分解析 · 第 2 行");
    await expect(
      files.getByRole("listitem").filter({ hasText: "page.tsx" }),
    ).toContainText("1 处组件使用");
    await expect(files).not.toContainText("核对姓名");
  }
});

test("129 纯源码发布后按授权展示目录和提问入口", async ({ page, browser }) => {
  await enter(page);
  await page.getByRole("button", { name: "源码来源" }).click();
  await page.getByLabel("来源名称").fill("权限样本129");
  const created = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url().endsWith("/sources"),
  );
  await page.getByRole("button", { name: "添加来源" }).click();
  const sid = (await (await created).json()).id;
  const panel = page.getByRole("region", { name: "导入项目" });
  await panel
    .getByLabel("选择项目目录")
    .setInputFiles(resolve("..", "tests", "fixtures", "parser-sample"));
  await panel.getByLabel("导入来源").selectOption(String(sid));
  await panel.getByRole("button", { name: "上传暂存" }).click();
  await panel.getByRole("checkbox", { name: /整套替换/ }).check();
  await panel.getByRole("button", { name: "确认替换范围" }).click();
  await panel
    .getByRole("button", { name: "发布快照" })
    .click({ timeout: 30000 });
  await expect(page.getByRole("region", { name: "已发布项目" })).toContainText(
    "权限样本129",
  );
  const reader = await browser.newPage();
  await reader.goto(process.env.KH_WEB_ORIGIN!);
  await reader.getByLabel("账号", { exact: true }).fill("reader");
  await reader
    .getByLabel("密码", { exact: true })
    .fill(process.env.KH_DEMO_PASSWORD!);
  await reader.getByRole("button", { name: "登录", exact: true }).click();
  await reader.getByRole("button", { name: /资料演示/ }).click();
  await expect(reader.getByText("新人导览", { exact: true })).toBeVisible();
  await expect(reader.getByRole("region", { name: "已发布项目" })).toHaveCount(
    0,
  );
  await page.getByLabel("可读成员 权限样本129").click();
  await page.getByLabel("允许 reader 读取").click();
  const section = reader.getByRole("region", { name: "已发布项目" });
  await section.getByText("项目目录 · 4 个文件").click({ timeout: 15000 });
  await expect(section).toContainText("部分解析 · 第 2 行");
  await expect(section).toContainText("技术栈证据");
  await expect(reader.getByLabel("向当前项目提问")).toBeEnabled();
  await page.getByLabel("撤销 reader 的读取权限").click();
  await expect(section).toHaveCount(0, { timeout: 12000 });
  await reader.close();
});

test("134 本人回看已更新、移动和删除的源码，另一成员无法打开", async ({
  page,
  browser,
}) => {
  async function enterHistory(p: Page, user: string) {
    await p.goto(process.env.KH_WEB_ORIGIN!);
    await p.getByLabel("账号", { exact: true }).fill(user);
    await p
      .getByLabel("密码", { exact: true })
      .fill(process.env.KH_DEMO_PASSWORD!);
    await p.getByRole("button", { name: "登录", exact: true }).click();
    await p.getByRole("button", { name: /源码回看/ }).click();
  }
  await enterHistory(page, "editor");
  await page.getByRole("button", { name: "已校验的源码回答" }).click();
  const other = await browser.newPage();
  await enterHistory(other, "reader");
  await page.setViewportSize({ width: 390, height: 844 });
  for (const [i, status] of ["已有更新", "已移动", "已删除"].entries()) {
    const response = page.waitForResponse((r) =>
      r.url().includes("/jobs/references/"),
    );
    await page.getByRole("button", { name: "查看原文 " + (i + 1) }).click();
    const url = (await response).url();
    const dialog = page.getByRole("dialog", { name: "引用原文" });
    await expect(dialog).toContainText(status);
    await expect(dialog).toContainText("快照");
    await expect(dialog.locator("mark")).toContainText(
      ["原始长行".repeat(150), "移动前", "删除前"][i],
    );
    if (!i) {
      await expect(dialog).toContainText("中文.py");
      await expect(dialog).toContainText("login");
      await expect(dialog).toContainText("第 1–2 行");
    }
    expect(
      await other.evaluate(async (path) => (await fetch(path)).status, url),
    ).toBe(404);
    await dialog.getByRole("button", { name: "收起原文" }).click();
  }
  await other.getByLabel("搜索源码").fill("登录");
  await other.getByRole("button", { name: "查找源码" }).click();
  await other
    .getByRole("button", { name: /中文.py.*login/ })
    .first()
    .click();
  await expect(other.getByLabel("源码原文")).toContainText("新版");
  await other.close();
});

test("143 146 无文档项目经 pi 查阅两个版本并隔离私人引用", async ({
  page,
  browser,
}) => {
  test.setTimeout(120000);
  async function open(p: Page, user: string) {
    await p.goto(process.env.KH_WEB_ORIGIN!);
    await p.getByLabel("账号", { exact: true }).fill(user);
    await p
      .getByLabel("密码", { exact: true })
      .fill(process.env.KH_DEMO_PASSWORD!);
    await p.getByRole("button", { name: "登录", exact: true }).click();
    await p.getByRole("button", { name: /源码问答验收/ }).click();
  }
  await open(page, "editor");
  await page.getByRole("button", { name: "源码来源" }).click();
  await page.getByLabel("来源名称").fill("纯代码143");
  const req = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url().endsWith("/sources"),
  );
  await page.getByRole("button", { name: "添加来源" }).click();
  const sid = (await (await req).json()).id;
  await page.getByLabel("模型外发 纯代码143").click();
  await page.getByLabel("路径与符号", { exact: true }).check();
  await page.getByLabel("源码片段", { exact: true }).check();
  await page.getByRole("button", { name: "保存外发授权" }).click();
  await expect(page.getByText("外发授权已保存。")).toBeVisible();
  await page.getByLabel("可读成员 纯代码143").click();
  await page.getByLabel("允许 reader 读取").click();
  await expect(page.getByLabel("撤销 reader 的读取权限")).toBeVisible();
  const panel = page.getByRole("region", { name: "导入项目" });
  const member = await browser.newPage();
  const outsider = await browser.newPage();
  await open(member, "reader");
  await open(outsider, "observer");
  async function send(value: number, question: string) {
    const dir = test.info().outputPath("v" + value);
    await mkdir(dir, { recursive: true });
    await writeFile(join(dir, "core.py"), "def calc(): return " + value);
    await panel.getByLabel("选择项目目录").setInputFiles(dir);
    await panel.getByLabel("导入来源").selectOption(String(sid));
    await panel.getByRole("button", { name: "上传暂存" }).click();
    await panel.getByRole("checkbox", { name: /整套替换/ }).check();
    await panel.getByRole("button", { name: "确认替换范围" }).click();
    const published = page.waitForResponse((r) => r.url().endsWith("/publish"));
    await panel
      .getByRole("button", { name: "发布快照" })
      .click({ timeout: 30000 });
    expect((await published).ok()).toBeTruthy();
    await member
      .getByLabel("向当前项目提问")
      .fill(question, { timeout: 15000 });
    await member.getByRole("button", { name: "继续提问" }).click();
    await expect(member.locator(".response").last()).toContainText(
      "return " + value,
      { timeout: 30000 },
    );
  }
  await send(171, "calc 如何实现");
  const reading = member
    .locator(".guideGrid section")
    .filter({ hasText: "推荐阅读入口" });
  await expect(reading).toContainText("core.py", { timeout: 20000 });
  await reading.getByRole("button", { name: "查看原文 1" }).click();
  await expect(reading.locator("mark")).toContainText("return 171");
  await reading.getByRole("button", { name: "收起原文" }).click();
  async function check(index: number, value: number) {
    const opened = member.waitForResponse((r) =>
      r.url().includes("/jobs/references/"),
    );
    await member
      .locator(".response")
      .nth(index)
      .getByRole("button", { name: "查看原文 1" })
      .click();
    const url = (await opened).url();
    await expect(member.locator("dialog mark")).toContainText(
      "return " + value,
    );
    expect(
      await outsider.evaluate(async (path) => (await fetch(path)).status, url),
    ).toBe(404);
    await member.getByRole("button", { name: "收起原文" }).click();
  }
  await check(0, 171);
  await send(272, "现在返回什么");
  await check(1, 272);
  await check(0, 171);
  await expect(
    outsider.getByRole("region", { name: "已发布项目" }),
  ).toHaveCount(0);
  await member.close();
  await outsider.close();
});

test("168 从注册路径追到处理函数与调用原文", async ({ page }) => {
  await enter(page);
  await page.getByRole("button", { name: "源码来源" }).click();
  await page.getByLabel("来源名称").fill("路由样本168");
  const created = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url().endsWith("/sources"),
  );
  await page.getByRole("button", { name: "添加来源" }).click();
  const sid = (await (await created).json()).id;
  const panel = page.getByRole("region", { name: "导入项目" });
  await panel
    .getByLabel("选择项目目录")
    .setInputFiles(resolve("..", "tests", "fixtures", "routes"));
  await panel.getByLabel("导入来源").selectOption(String(sid));
  await panel.getByRole("button", { name: "上传暂存" }).click();
  await panel.getByRole("checkbox", { name: /整套替换/ }).check();
  await panel.getByRole("button", { name: "确认替换范围" }).click();
  await panel
    .getByRole("button", { name: "发布快照" })
    .click({ timeout: 30000 });
  const view = page.getByRole("region", { name: "已发布项目" });
  await expect(view).toContainText("路由样本168");
  for (const [kind, q, name, body] of [
    ["route", "books", "处理函数 · show", "def show"],
    ["call", "show", "show → lookup", "return lookup()"],
  ]) {
    await view.getByLabel("查询关系").selectOption(kind);
    await view.getByLabel("搜索源码").fill(q);
    await view.getByRole("button", { name: "查找源码" }).click();
    await view
      .getByRole("button", { name: new RegExp(name) })
      .first()
      .click();
    await expect(view.getByLabel("源码原文")).toContainText(body);
  }
});

test("181 自测副本导入、阅读登录实现与历史回看", async ({ page }) => {
  test.setTimeout(120000);
  const python = resolve(
    "..",
    ".venv",
    process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
  );
  const dir = test.info().outputPath("knowhub");
  await mkdir(dir, { recursive: true });
  execFileSync(
    python,
    [
      "-c",
      [
        "from self_sample import files",
        "from pathlib import Path",
        "import sys",
        "for p,data in files().items():",
        "    out=Path(sys.argv[1])/p",
        "    out.parent.mkdir(parents=True,exist_ok=True)",
        "    out.write_bytes(data)",
      ].join("\n"),
      dir,
    ],
    {
      cwd: resolve(".."),
      env: {
        ...process.env,
        PYTHONPATH: ["backend", "tests"].join(
          process.platform === "win32" ? ";" : ":",
        ),
      },
    },
  );
  await page.goto(process.env.KH_WEB_ORIGIN!);
  await page.getByLabel("账号", { exact: true }).fill("editor");
  await page
    .getByLabel("密码", { exact: true })
    .fill(process.env.KH_DEMO_PASSWORD!);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await page.getByRole("button", { name: /源码问答验收/ }).click();
  await page.getByRole("button", { name: "源码来源" }).click();
  await page.getByLabel("来源名称").fill("新人自测181");
  const created = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url().endsWith("/sources"),
  );
  await page.getByRole("button", { name: "添加来源" }).click();
  const sid = (await (await created).json()).id;
  const panel = page.getByRole("region", { name: "导入项目" });
  async function publish() {
    await panel.getByLabel("选择项目目录").setInputFiles(dir);
    await panel.getByLabel("导入来源").selectOption(String(sid));
    await panel.getByRole("button", { name: "上传暂存" }).click();
    await panel.getByRole("checkbox", { name: /整套替换/ }).check();
    await panel.getByRole("button", { name: "确认替换范围" }).click();
    const sent = page.waitForResponse((r) => r.url().endsWith("/publish"));
    await panel
      .getByRole("button", { name: "发布快照" })
      .click({ timeout: 45000 });
    expect((await sent).ok()).toBeTruthy();
  }
  await publish();
  const reading = page
    .locator(".guideGrid section")
    .filter({ hasText: "推荐阅读入口" });
  await expect(reading).toContainText("backend/app/api/auth.py", {
    timeout: 20000,
  });
  const view = page.getByRole("region", { name: "已发布项目" });
  await view.getByLabel("精确定位").check();
  await view.getByLabel("搜索源码").fill("login");
  await view.getByRole("button", { name: "查找源码" }).click();
  await view
    .getByRole("button", { name: /auth.py.*login/ })
    .first()
    .click();
  await expect(view.getByLabel("源码原文")).toContainText("verify_and_update");
  await page.getByLabel("向当前项目提问").fill("login");
  await page.getByRole("button", { name: "继续提问" }).click();
  const answer = page.locator(".response").last();
  await expect(answer).toContainText("站内检索", { timeout: 20000 });
  const ref = answer.getByRole("button", { name: "查看原文 1", exact: true });
  await ref.click();
  const dialog = page.getByRole("dialog", { name: "引用原文" });
  await expect(dialog.locator("mark")).toContainText("async def login");
  await dialog.getByRole("button", { name: "收起原文" }).click();
  await writeFile(
    join(dir, "backend/app/api/auth.py"),
    "\n# updated sample\n",
    { flag: "a" },
  );
  await publish();
  await ref.click();
  await expect(dialog).toContainText("文件已有更新");
  await expect(dialog.locator("mark")).toContainText("async def login");
});

test("214 逐文件限定能力、纯文本阅读与撤权", async ({ page, browser }) => {
  test.setTimeout(90000);
  await enter(page);
  const dir = test.info().outputPath("mixed");
  await mkdir(dir, { recursive: true });
  await writeFile(
    join(dir, "View.vue"),
    "<template>safe</template>\n<script>window.injected=1</script>",
  );
  await writeFile(join(dir, "unit.py"), "def ok(): pass\ndef broken(");
  await writeFile(join(dir, "client.py"), "import unit");
  await page.getByRole("button", { name: "源码来源" }).click();
  await page.getByLabel("来源名称").fill("多语言214");
  const created = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url().endsWith("/sources"),
  );
  await page.getByRole("button", { name: "添加来源" }).click();
  const sid = (await (await created).json()).id;
  const panel = page.getByRole("region", { name: "导入项目" });
  await panel.getByLabel("选择项目目录").setInputFiles(dir);
  await panel.getByLabel("导入来源").selectOption(String(sid));
  await panel.getByRole("button", { name: "上传暂存" }).click();
  await expect(panel.getByLabel("暂存清单")).toContainText("文本索引");
  await panel.getByRole("checkbox", { name: /整套替换/ }).check();
  await panel.getByRole("button", { name: "确认替换范围" }).click();
  await panel
    .getByRole("button", { name: "发布快照" })
    .click({ timeout: 35000 });
  const view = page.getByRole("region", { name: "已发布项目" });
  await view.getByText("项目目录 · 3 个文件").click({ timeout: 15000 });
  const list = view.getByLabel("项目路径").filter({ hasText: "View.vue" });
  const vue = list.getByRole("listitem").filter({ hasText: "View.vue" });
  await expect(vue).toContainText("仅文本");
  await expect(list).toContainText("部分解析 · 第 2 行");
  await expect(list).toContainText("关系分析");
  await vue.getByRole("button", { name: "在此文件查找" }).click();
  await expect(view.getByLabel("精确定位")).toHaveCount(0);
  await expect(view.getByLabel("查询关系")).toHaveCount(0);
  await view.getByLabel("搜索源码").fill("safe");
  await view.getByRole("button", { name: "查找源码" }).click();
  await view
    .getByRole("button", { name: /View.vue.*第/ })
    .first()
    .click();
  await expect(view.getByLabel("源码原文")).toContainText("<script>");
  await expect(view.locator("pre script")).toHaveCount(0);
  await list
    .getByRole("listitem")
    .filter({ hasText: "unit.py" })
    .getByRole("button")
    .click();
  await expect(view.getByLabel("精确定位")).toBeVisible();
  await list
    .getByRole("listitem")
    .filter({ hasText: "client.py" })
    .getByRole("button")
    .click();
  await expect(view.getByLabel("查询关系").locator("option")).toHaveCount(2);
  const other = await browser.newPage();
  await other.goto(process.env.KH_WEB_ORIGIN!);
  await other.getByLabel("账号", { exact: true }).fill("reader");
  await other
    .getByLabel("密码", { exact: true })
    .fill(process.env.KH_DEMO_PASSWORD!);
  await other.getByRole("button", { name: "登录", exact: true }).click();
  await other.getByRole("button", { name: /资料演示/ }).click();
  await expect(other.getByText("新人导览", { exact: true })).toBeVisible();
  await expect(
    other.getByText(/View.vue|部分解析|多语言214|项目目录 · 3 个文件/),
  ).toHaveCount(0);
  await other.close();
});
