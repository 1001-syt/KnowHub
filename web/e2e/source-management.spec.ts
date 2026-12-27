import { expect, test, type Page } from "@playwright/test";

test.skip(!process.env.KH_DOCUMENT_TEST);

async function enter(page: Page, account: string) {
  await page.goto(process.env.KH_WEB_ORIGIN!);
  await page.getByLabel("账号", { exact: true }).fill(account);
  await page
    .getByLabel("密码", { exact: true })
    .fill(process.env.KH_DEMO_PASSWORD!);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await page.getByRole("button", { name: /资料演示/ }).click();
  await expect(
    page.getByRole("heading", { name: "资料演示", exact: true }),
  ).toBeVisible();
}

test("95 负责人登记两个源码来源并独立启停", async ({ page, browser }) => {
  await enter(page, "editor");
  const open = page.getByRole("button", { name: "源码来源" });
  await open.focus();
  await page.keyboard.press("Enter");
  const panel = page.getByRole("region", { name: "源码来源管理" });
  await expect(panel).toBeVisible();
  for (const [name, kind] of [
    ["港区服务", "directory"],
    ["港区客户端", "zip"],
  ]) {
    await panel.getByLabel("来源名称").fill(name);
    await panel.getByLabel("来源类型").selectOption(kind);
    await panel.getByRole("button", { name: "添加来源" }).click();
    await expect(panel.getByText(name, { exact: true })).toBeVisible();
  }
  const server = panel.getByRole("listitem").filter({ hasText: "港区服务" });
  const client = panel.getByRole("listitem").filter({ hasText: "港区客户端" });
  await expect(server).toContainText("本地目录");
  await expect(client).toContainText("ZIP");
  await server.getByRole("button", { name: "停用 港区服务" }).click();
  await expect(server).toContainText("已停用");
  await page.reload();
  await open.click();
  await expect(server).toContainText("已停用");
  await expect(client).toContainText("已启用");
  await page.setViewportSize({ width: 390, height: 844 });
  await server.getByRole("button", { name: "启用 港区服务" }).click();
  await expect(server).toContainText("已启用");
  expect(
    await page.evaluate(() => document.body.scrollWidth),
  ).toBeLessThanOrEqual(390);
  await open.click();
  await expect(panel).toHaveCount(0);

  const reader = await browser.newPage();
  await enter(reader, "reader");
  await expect(reader.getByRole("button", { name: "源码来源" })).toHaveCount(0);
  await reader.close();
});

test("96 负责人授予及撤销来源权限后，成员同一会话立即生效", async ({
  page,
  browser,
}) => {
  await enter(page, "editor");
  await page.getByRole("button", { name: "源码来源" }).click();
  await page.getByLabel("来源名称").fill("港区调度96");
  const created = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url().endsWith("/sources"),
  );
  await page.getByRole("button", { name: "添加来源" }).click();
  const response = await created;
  expect(response.status()).toBe(201);
  const url = response.url() + "/" + (await response.json()).id;
  const reader = await browser.newPage();
  await enter(reader, "reader");
  const status = async () => (await reader.request.get(url)).status();
  expect(await status()).toBe(404);
  const open = page.getByRole("button", { name: "可读成员 港区调度96" });
  await open.click();
  const panel = page.getByRole("region", { name: "港区调度96 的可读成员" });
  await expect(panel).toContainText("未授权");
  await panel.getByRole("button", { name: "允许 reader 读取" }).click();
  await expect(panel).toContainText("已授权");
  expect(await status()).toBe(200);
  await open.click();
  await expect(panel).toHaveCount(0);
  await open.click();
  await expect(panel).toContainText("已授权");
  await page.setViewportSize({ width: 390, height: 844 });
  await panel.getByRole("button", { name: "撤销 reader 的读取权限" }).click();
  await expect(panel).toContainText("未授权");
  expect(await status()).toBe(404);
  expect(
    await page.evaluate(() => document.body.scrollWidth),
  ).toBeLessThanOrEqual(390);
  await reader.close();
});

test("97 来源模型外发默认关闭、按类授权、冲突重读与撤销", async ({ page }) => {
  await enter(page, "editor");
  const open = async (p: Page) => {
    await p.getByRole("button", { name: "源码来源" }).click();
    await p.getByRole("button", { name: "模型外发 港区外发97" }).click();
    return p.getByRole("region", { name: "港区外发97 的模型外发" });
  };
  await page.getByRole("button", { name: "源码来源" }).click();
  await page.getByLabel("来源名称").fill("港区外发97");
  await page.getByRole("button", { name: "添加来源" }).click();
  await page.getByRole("button", { name: "模型外发 港区外发97" }).click();
  const panel = page.getByRole("region", { name: "港区外发97 的模型外发" });
  await expect(panel).toContainText("当前版本 0");
  await expect(panel.getByRole("checkbox")).toHaveCount(4);
  await expect(panel.getByRole("checkbox", { checked: true })).toHaveCount(0);
  const stale = await page.context().newPage();
  await stale.goto(page.url());
  const old = await open(stale);
  await expect(old).toContainText("当前版本 0");

  const docs = panel.getByRole("checkbox", { name: "文档" });
  const save = panel.getByRole("button", { name: "保存外发授权" });
  await expect(save).toBeDisabled();
  await docs.check();
  await save.click();
  await expect(panel).toContainText("当前版本 1");
  await old.getByRole("checkbox", { name: "源码片段" }).check();
  await old.getByRole("button", { name: "保存外发授权" }).click();
  await expect(old.getByRole("alert")).toContainText("已重新读取");
  await expect(old.getByRole("checkbox", { name: "文档" })).toBeChecked();
  await expect(
    old.getByRole("checkbox", { name: "源码片段" }),
  ).not.toBeChecked();
  await stale.close();

  await page.reload();
  await open(page);
  await expect(docs).toBeChecked();
  await expect(panel.getByRole("checkbox", { checked: true })).toHaveCount(1);
  await page.setViewportSize({ width: 390, height: 844 });
  await docs.uncheck();
  await save.click();
  await expect(panel).toContainText("当前版本 2");
  await expect(panel.getByRole("checkbox", { checked: true })).toHaveCount(0);
  await panel.getByRole("button", { name: "变更记录" }).click();
  const entries = panel.getByRole("listitem");
  await expect(entries.first()).toContainText("版本 2 · 全部关闭");
  await expect(entries.nth(1)).toContainText("版本 1 · 文档");
  await expect(entries.first()).toContainText("操作人 #");
  await expect(entries.first().locator("time")).toHaveAttribute(
    "datetime",
    /T/,
  );
  expect(
    await page.evaluate(() => document.body.scrollWidth),
  ).toBeLessThanOrEqual(390);
});

test("149 只读凭据不写入浏览器存储", async ({ page }) => {
  await enter(page, "editor");
  await page.getByRole("button", { name: "源码来源" }).click();
  await page.getByLabel("来源名称").fill("只读样本");
  await page.getByLabel("来源类型").selectOption("github");
  await page.getByRole("button", { name: "添加来源" }).click();
  await page.getByText("连接仓库", { exact: true }).click();
  await page.getByLabel("仓库路径").fill("org/demo");
  await page.getByLabel("开始日期").fill("2026-01-01");
  await page.getByLabel("结束日期").fill("2026-01-31");
  await page.getByLabel("只读令牌").fill("local-canary-149");
  await page.route("**/repository", (route) =>
    route.fulfill({
      json: { repository: "org/demo", credential: true, scope: "", branch: "" },
    }),
  );
  const saved = page.waitForRequest(
    (r) => r.url().endsWith("/repository") && r.method() === "PUT",
  );
  await page.getByRole("button", { name: "验证并保存" }).click();
  expect((await saved).postDataJSON()).toMatchObject({
    since: "2026-01-01",
    until: "2026-01-31",
  });
  await expect(page.getByText(/已配置凭据/)).toBeVisible();
  await expect(page.getByLabel("只读令牌")).toHaveValue("");
  expect(
    await page.evaluate(() =>
      JSON.stringify([localStorage, sessionStorage, document.cookie]),
    ),
  ).not.toContain("local-canary-149");
});

test("161 时间线展示事件、缺失日期和冲突提示", async ({ page }) => {
  await enter(page, "reader");
  await page.route("**/code/timeline", (route) =>
    route.fulfill({
      json: {
        cutoff: "2026-01-31T23:59:59Z",
        conflicts: [["2026-01-01", "2026-01-04"]],
        events: [
          {
            kind: "merged",
            at: "2026-01-04T14:00:00Z",
            text: "示例请求",
            path: "org/demo",
            url: "https://github.com/org/demo/pull/3",
            snapshot_id: "snapshot-3",
          },
        ],
        undated: [
          { kind: "change", text: "更新说明", path: "notes.md", version_id: 2 },
        ],
      },
    }),
  );
  await page.getByRole("button", { name: "项目时间线", exact: true }).click();
  const panel = page.getByRole("region", { name: "项目时间线" });
  await expect(panel).toContainText("合并");
  await expect(panel).toContainText("冲突");
  await expect(panel).toContainText("业务日期未说明");
  await expect(panel.getByRole("link")).toHaveAttribute(
    "href",
    "https://github.com/org/demo/pull/3",
  );
});
