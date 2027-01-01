import { test, expect, Page } from "@playwright/test";
test.skip(!process.env.KH_DOCUMENT_TEST);
async function login(page: Page, user: string) {
  page.setDefaultTimeout(25000);
  await page.goto(process.env.KH_WEB_ORIGIN!);
  const button = page.getByRole("button", { name: "登录", exact: true });
  await expect(button).toBeEnabled({ timeout: 20000 });
  await page.getByLabel("账号", { exact: true }).fill(user);
  await page
    .getByLabel("密码", { exact: true })
    .fill(process.env.KH_DEMO_PASSWORD!);
  await button.click();
  await expect(page.getByText("退出登录", { exact: true })).toBeVisible({
    timeout: 25000,
  });
}
async function open(page: Page) {
  await page.getByRole("button", { name: /引用测试/ }).click();
  await page.getByText("项目知识与依据", { exact: true }).click();
}
async function publish(page: Page, seconds: number) {
  return page.evaluate(async (seconds) => {
    const projects = await (await fetch("/api/projects")).json();
    const pid = projects.find(
      (p: { name: string }) => p.name === "引用测试",
    ).id;
    const base = "/api/projects/" + pid;
    async function post(path: string, data: object) {
      const csrf = (await (await fetch("/api/auth/csrf")).json()).csrf;
      const r = await fetch(base + path, {
        method: "POST",
        headers: {
          "X-CSRF-Token": csrf,
          ...(data instanceof FormData
            ? {}
            : { "Content-Type": "application/json" }),
        },
        body: data instanceof FormData ? data : JSON.stringify(data),
      });
      if (!r.ok) throw Error(path + ":" + r.status);
      return r.json();
    }
    const form = new FormData();
    const path = "config293.md";
    form.append(
      "files",
      new File(["production login.timeout=" + seconds + "s"], path, {
        type: "text/markdown",
      }),
    );
    form.append("paths", JSON.stringify([path]));
    form.append("token", (await post("/imports/preview", form)).token);
    await post("/imports", form);
    for (let i = 0; i < 160; i++) {
      const entries = await (await fetch(base + "/knowledge")).json();
      const rows = entries.filter((r: { path: string }) => r.path === path);
      if (rows.length === (seconds === 30 ? 1 : 2)) {
        const key = rows.find((r: { current: boolean }) => r.current).key;
        await post("/knowledge/status", { key, status: "active" });
        return { key, pid };
      }
      await new Promise((resolve) => setTimeout(resolve, 250));
    }
    throw Error("publication timeout");
  }, seconds);
}
test("293 反馈从错误结论到修订复问", async ({ browser }) => {
  test.setTimeout(210000);
  const owner = await browser.newPage(),
    reader = await browser.newPage(),
    other = await browser.newPage();
  let start = Date.now();
  function measure(step: string, operations: number) {
    console.log("293", step, Date.now() - start, "ms", operations, "actions");
    start = Date.now();
  }
  try {
    await login(owner, "editor");
    const { key, pid } = await publish(owner, 30);
    await open(owner);
    await login(reader, "reader");
    await open(reader);
    start = Date.now();
    await reader.getByLabel("模块或对象").fill("login.timeout");
    await reader.getByLabel("核对问题").fill("私人293 生产 login.timeout 配置");
    await reader.getByRole("button", { name: "核对依据", exact: true }).click();
    await reader.getByText("反馈此结论", { exact: true }).click();
    for (let i = 0; i < 2; i++) {
      const saved = reader.waitForResponse(
        (r) => r.url().endsWith("/feedback") && r.request().method() === "POST",
      );
      await reader
        .getByRole("button", { name: "内容过期", exact: true })
        .click();
      expect((await saved).ok()).toBeTruthy();
    }
    measure("mark", 6);
    await reader.getByText("我的反馈", { exact: true }).click();
    await reader.getByText("预览共享", { exact: true }).click();
    await reader.getByLabel(/共享说明/).fill("核实生产值");
    const shared = reader.waitForResponse((r) => r.url().endsWith("/share"));
    await reader.getByText("确认共享", { exact: true }).click();
    expect((await shared).status()).toBe(200);
    await expect(reader.getByText(/已共享/).last()).toBeVisible();
    measure("share", 4);
    const todo = owner.getByText("反馈待办", { exact: true });
    await todo.click();
    await expect(owner.getByText("待办 1 条", { exact: true })).toBeVisible();
    await expect(owner.getByText(/私人293/)).toHaveCount(0);
    await owner.getByLabel("处理说明").fill("领取核实");
    await owner.getByText("保存处理", { exact: true }).click();
    await expect(owner.getByText(/领取核实/)).toHaveCount(1);
    measure("claim", 3);
    const next = await publish(owner, 45);
    await owner.getByLabel("处理动作").selectOption("verify");
    await owner.getByLabel("修订编号", { exact: false }).fill(next.key);
    await owner.getByLabel("处理说明").fill("已发布新值");
    await owner.getByText("保存处理", { exact: true }).click();
    await expect(owner.getByText(/已发布新值/)).toHaveCount(1);
    measure("publish + link", 4);
    await reader.reload();
    await expect(
      reader.getByRole("heading", { name: "引用测试", exact: true }),
    ).toBeVisible({ timeout: 20000 });
    await reader.getByText("我的反馈", { exact: true }).click();
    await reader.getByText("确认在原范围站内复问").click();
    await expect(reader.getByText(/新结论.*45s/)).toBeVisible({
      timeout: 15000,
    });
    await expect(reader.getByText(/原结论.*30s/)).toBeVisible();
    for (const id of [key, next.key])
      await reader
        .locator("summary")
        .filter({ hasText: "config293.md " + id })
        .first()
        .click();
    measure("reload + recheck", 5);
    await reader.getByText("确认已解决", { exact: true }).click();
    await expect(reader.getByText(/已确认解决/).first()).toBeVisible();
    await todo.click();
    await expect(owner.getByText("待办 0 条", { exact: true })).toBeVisible();
    measure("confirm + refresh", 2);
    await login(other, "observer");
    for (const suffix of ["", "/team", "/gaps"])
      expect(
        (
          await other.request.get(
            process.env.KH_WEB_ORIGIN! +
              "/api/projects/" +
              pid +
              "/feedback" +
              suffix,
          )
        ).status(),
      ).toBe(403);
  } finally {
    await Promise.all([reader.close(), owner.close(), other.close()]);
  }
});
