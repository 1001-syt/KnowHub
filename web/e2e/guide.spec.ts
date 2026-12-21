import { test, expect } from "@playwright/test";
test("71–72 进入导览、原文与跨项目提问隔离", async ({ page }) => {
  test.skip(!process.env.KH_DOCUMENT_TEST);
  page.setDefaultTimeout(12000);

  await page.goto(process.env.KH_WEB_ORIGIN!);
  await page.getByLabel("账号").fill("guideuser");
  await page
    .getByLabel("密码", { exact: true })
    .fill(process.env.KH_DEMO_PASSWORD!);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await page.getByRole("button", { name: /远航/ }).click();
  await expect(page.getByRole("heading", { name: "新人导览" })).toBeVisible();
  await expect(page.getByText(/暂无有效资料/)).toBeVisible();
  await expect(page.getByLabel("选择文件", { exact: true })).toBeEnabled();
  await page.getByLabel("选择文件", { exact: true }).setInputFiles({
    name: "远航.md",
    mimeType: "text/markdown",
    buffer: Buffer.from("# 远航说明\n\n背景：天枢 北岸\n目标：缩短等待"),
  });
  await expect(page.getByText("新增", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "确认导入", exact: true }).click();
  await expect(page.getByText("已生效", { exact: true })).toBeVisible({
    timeout: 15000,
  });
  await expect(page.getByRole("heading", { name: "阅读顺序" })).toBeVisible({
    timeout: 13000,
  });
  await expect(page.locator(".guideGrid h3")).toHaveCount(6);
  await page.getByRole("button", { name: "查看原文 1" }).first().click();
  await expect(page.locator("mark").last()).toContainText("北岸");
  await page.getByText("阅读当前文档").click();
  await expect(page.getByRole("heading", { name: "远航说明" })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(() => document.body.scrollWidth),
  ).toBeLessThanOrEqual(390);
  const original = await page.locator(".guideGrid").innerText();
  expect(original).toContain("北岸");
  const old = await page.evaluate(async () => {
    const p = (await (await fetch("/api/projects")).json()).find(
      (x: { name: string }) => x.name === "远航",
    );
    return await (await fetch("/api/projects/" + p.id + "/guide")).json();
  });
  await page.route("**/guide", async (route) => {
    await route.fulfill({ json: { ...old, state: "generating", stale: true } });
  });
  await expect(page.getByText(/导览正在生成/)).toBeVisible({ timeout: 8000 });
  await expect(page.getByText(/已过期/)).toBeVisible();
  await page.getByLabel("选择文件", { exact: true }).setInputFiles({
    name: "远航.md",
    mimeType: "text/markdown",
    buffer: Buffer.from("# 远航说明\n\n背景：天枢 南岸"),
  });
  await expect(page.getByText("替换", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "确认导入", exact: true }).click();
  await expect
    .poll(
      async () =>
        await page.evaluate(
          async (id) => {
            return (
              await (await fetch("/api/projects/" + id + "/documents")).json()
            )[0].version;
          },
          await page.evaluate(
            async () =>
              (await (await fetch("/api/projects")).json()).find(
                (p: { name: string }) => p.name === "远航",
              ).id,
          ),
        ),
      { timeout: 15000 },
    )
    .toBe(2);
  const submitted = page.waitForRequest((r) => r.url().endsWith("/questions"));
  await expect(page.locator(".prompts button")).toHaveCount(3);
  await page.getByText("这个项目要解决什么问题？").click();
  const req = await submitted;
  expect(req.postData()).not.toContain("北岸");
  expect(req.url()).toContain(
    "/projects/" +
      (await page.evaluate(
        async () =>
          (await (await fetch("/api/projects")).json()).find(
            (p: { name: string }) => p.name === "远航",
          ).id,
      )) +
      "/conversations/",
  );
  await expect(page.locator(".response").last()).toContainText("南岸", {
    timeout: 20000,
  });
  await expect(page.locator(".response").last()).not.toContainText("北岸");
  await page.getByLabel("向当前项目提问").fill("天枢在哪里？");
  const next = page.waitForRequest((r) => r.url().endsWith("/questions"));
  await page.getByRole("button", { name: "继续提问" }).click();
  expect((await next).url()).toBe(req.url());
  await expect(page.locator(".response")).toHaveCount(2, { timeout: 15000 });
  await expect(page.locator(".response").last()).toContainText("南岸", {
    timeout: 15000,
  });
  await page.unroute("**/guide");
  await page.route("**/guide", (route) =>
    route.fulfill({ json: { state: "failed", guide: null } }),
  );
  await expect(page.getByText("重试导览")).toBeVisible({ timeout: 8000 });
  await expect(page.locator("mark")).toHaveCount(0);
  await page.unroute("**/guide");
  await page.getByText("返回项目列表").click();
  await page.getByRole("button", { name: /青山/ }).click();
  await expect(page.getByText(/暂无有效资料/)).toBeVisible();
  await expect(page.locator(".response,.prompts")).toHaveCount(0);
  await expect(page.getByText(/南岸|北岸/)).toHaveCount(0);
});
