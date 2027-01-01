import { test, expect } from "@playwright/test";

test.skip(!process.env.KH_DOCUMENT_TEST);
test("252 普通会话直接查项目知识", async ({ page }) => {
  test.setTimeout(150000);
  const login = async (user: string) => {
    const submit = page.getByRole("button", { name: "登录", exact: true });
    await expect(submit).toBeEnabled({ timeout: 15000 });
    await page.getByLabel("账号", { exact: true }).fill(user);
    await page
      .getByLabel("密码", { exact: true })
      .fill(process.env.KH_DEMO_PASSWORD!);
    const auth = page.waitForResponse(
      (r) =>
        r.url().endsWith("/api/auth/login") && r.request().method() === "POST",
      { timeout: 15000 },
    );
    await submit.click();
    expect((await auth).ok()).toBeTruthy();
    await expect(
      page.getByRole("button", { name: "私人研究", exact: true }),
    ).toBeVisible({ timeout: 15000 });
  };
  await page.goto(process.env.KH_WEB_ORIGIN!);
  await login("editor");
  const names = ["统一甲", "统一乙"];
  const seed = async (names: string[]) =>
    page.evaluate(async (names) => {
      async function request(url: string, data?: object) {
        const init: RequestInit = {};
        if (data) {
          const csrf = (await (await fetch("/api/auth/csrf")).json()).csrf;
          init.method = "POST";
          init.headers = {
            "X-CSRF-Token": csrf,
            ...(data instanceof FormData
              ? {}
              : { "Content-Type": "application/json" }),
          };
          init.body = data instanceof FormData ? data : JSON.stringify(data);
        }
        const response = await fetch("/api" + url, init);
        if (!response.ok) throw Error(url + " " + response.status);
        return response.json();
      }
      const projects = await request("/projects");
      for (const [i, name] of names.entries()) {
        const root =
          "/projects/" +
          projects.find((p: { name: string }) => p.name === name).id;
        const base = root + "/knowledge";
        const docs = [
          "登录方案\n登录采用单点认证",
          "问题：登录\n候选：密码、单点认证\n决定：单点认证\n原因：减少重复验证",
          "登录已上线 2026-12-01",
          "生产配置\nproduction login.timeout=" +
            (i ? 60 : 30) +
            "s\ntest login.timeout=90s",
        ];
        if (!i)
          docs.push(
            "类型：故障复盘\n现象：登录超时\n原因：连接池耗尽\n处理：扩容连接池\n条件：高峰",
            "类型：已解决工单\n现象：登录超时\n原因：证书变更\n处理：更新信任链\n条件：换证后",
          );
        if (names.length === 1)
          docs.splice(0, docs.length, "新版方案\n登录采用新方案");
        const paths = docs.map((_, j) => "check252-" + j + ".md");
        const form = new FormData();
        docs.forEach((d, j) =>
          form.append(
            "files",
            new File([d], paths[j], { type: "text/markdown" }),
          ),
        );
        form.append("paths", JSON.stringify(paths));
        const preview = await request(root + "/imports/preview", form);
        form.append("token", preview.token);
        await request(root + "/imports", form);
        for (let attempt = 0; attempt < 90; attempt++) {
          const rows = await request(base);
          const keys = paths.map(
            (path) => rows.find((r: { path: string }) => r.path === path)?.key,
          );
          if (names.length === 1) {
            if (
              rows.filter((r: { path: string }) => r.path === paths[0])
                .length === 2
            )
              return;
          } else if (keys.every(Boolean)) {
            for (const key of keys.slice(0, 4))
              await request(base + "/status", { key, status: "active" });
            await request(base + "/classify", {
              key: keys[2],
              kind: "development",
            });
            await request(base + "/decisions", {
              ref: { key: keys[1], first: 1, last: 4 },
              stage: "confirmed",
            });
            for (const key of keys.slice(4)) {
              const candidate = await request(base + "/experiences", {
                refs: [{ key, first: 1, last: 5 }],
              });
              await request(base + "/experiences/" + candidate.id, {
                action: "approved",
              });
            }
            break;
          }
          if (attempt === 89) throw Error("导入超时");
          await new Promise((r) => setTimeout(r, 500));
        }
      }
    }, names);
  await seed(names);
  await page.getByRole("button", { name: /统一甲/ }).click();
  await page.getByText("项目知识与依据", { exact: true }).click();
  const workspace = page.getByRole("region", { name: "项目知识与依据" });
  const versions = workspace.getByLabel("资料版本", { exact: true });
  await expect(versions.locator("option")).toHaveCount(7);
  await versions.selectOption({ index: 1 });
  await workspace
    .getByRole("button", { name: "登记类型", exact: true })
    .click();
  await expect(workspace).toContainText("已保存。");
  await expect(workspace).toContainText("经验审核");
  await page.getByText("退出登录", { exact: true }).click();
  await login("reader");
  await page.getByRole("button", { name: /统一甲/ }).click();
  await expect(
    page.getByRole("heading", { name: "项目问答 · 统一甲" }),
  ).toBeVisible();
  const input = page.getByLabel("向当前项目提问");
  const pid = await page.evaluate(
    async () =>
      (await (await fetch("/api/projects")).json()).find(
        (p: { name: string }) => p.name === "统一甲",
      ).id,
  );
  async function ask(q: string, expected: string) {
    const sent = page.waitForResponse(
      (r) => r.url().endsWith("/questions") && r.request().method() === "POST",
    );
    await input.fill(q);
    await page.getByRole("button", { name: "继续提问", exact: true }).click();
    const response = await sent;
    expect(response.url()).toContain("/projects/" + pid + "/conversations/");
    expect(response.status()).toBe(202);
    await expect(
      page.locator(".turn").last().locator(".response"),
    ).toContainText(expected, { timeout: 30000 });
    await expect(input).toBeEnabled();
  }
  await ask("登录当前方案", "登录采用单点认证");
  await ask("为什么选它？", "减少重复验证");
  const why = page.locator(".turn").last();
  await why.getByRole("button", { name: /check252-1.md.*行 1–4/ }).click();
  await expect(why.locator("pre")).toContainText("原因：减少重复验证");
  await ask("登录何时上线", "2026-12-01");
  await ask("登录超时有什么经验", "连接池耗尽");
  const searches: number[][] = [];
  page.on("request", (req) => {
    if (req.method() === "POST" && req.url().endsWith("/api/research"))
      searches.push(req.postDataJSON().projects);
  });
  const question = "跨项目比较生产 login.timeout 配置";
  const panel = page.getByRole("region", { name: "私人研究" });
  const exit = panel.getByRole("button", { name: "返回普通项目" });
  async function transfer() {
    await input.fill(question);
    await page.getByRole("button", { name: "继续提问", exact: true }).click();
    await expect(panel.getByLabel("研究问题")).toHaveValue(question);
    await expect(panel.getByRole("checkbox", { checked: true })).toHaveCount(0);
  }
  await transfer();
  await exit.click();
  await transfer();
  await panel.getByLabel("统一甲").check();
  const start = panel.getByRole("button", { name: "开始研究" });
  await expect(start).toBeDisabled();
  expect(searches).toHaveLength(0);
  await panel.getByLabel("统一乙").check();
  await start.click();
  await expect(panel.getByText("导出研究记录", { exact: true })).toBeVisible({
    timeout: 30000,
  });
  await expect(panel).toContainText("30s");
  await expect(panel).toContainText("60s");
  const exported = await panel
    .getByText("导出研究记录")
    .evaluate(async (a) => (await fetch((a as HTMLAnchorElement).href)).json());
  for (const [i, group] of exported.groups.entries()) {
    const value = group.name === "统一甲" ? "30s" : "60s";
    const cell = panel.locator("article section").nth(i);
    await cell.getByRole("button", { name: /原文/ }).first().click();
    await expect(cell.locator("pre:visible").first()).toContainText(
      "login.timeout=" + value,
    );
    const ref = group.refs[group.comparison.configuration.refs[0]];
    expect(ref.project_id).toBe(group.project_id);
    expect(ref.path).toBe("check252-3.md");
    expect(ref.first).toBe(2);
    expect(ref.text).toContain(value);
  }
  const scope = await page.evaluate(async () =>
    (await (await fetch("/api/projects")).json())
      .filter((p: { name: string }) => ["统一甲", "统一乙"].includes(p.name))
      .map((p: { id: number }) => p.id),
  );
  expect(searches).toHaveLength(1);
  expect(new Set(searches[0])).toEqual(new Set(scope));
  await exit.click();
  await ask("生产 login.timeout 配置", "30s");
  await ask("测试环境呢", "90s");
  await ask("登录当前方案、支付何时上线", "进度缺少日期和状态");
  const partial = page.locator(".turn").last();
  await partial.getByRole("button", { name: /check252-0.md/ }).click();
  await expect(partial.locator("pre")).toHaveText("登录采用单点认证");
  await expect(page.locator(".ask")).not.toContainText("60s");
  await expect(page.locator(".ask")).not.toContainText(question);
  await page.getByText("项目知识与依据", { exact: true }).click();
  await expect(page.getByLabel("模块或对象")).toBeVisible();
  await ask("登录当前方案、何时上线", "2026-12-01");
  const answer = page.locator(".turn").last();
  const first = answer.getByRole("button", { name: /check252-0.md.*行 2–2/ });
  await first.click();
  await expect(answer.locator("pre")).toHaveText("登录采用单点认证");
  await expect(answer).toContainText("业务日期未知");
  await answer.getByRole("button", { name: /check252-2.md.*行 1–1/ }).click();
  await expect(answer.locator("pre").last()).toHaveText(
    "登录已上线 2026-12-01",
  );
  await expect(answer).toContainText("业务日期 2026-12-01");
  await page.getByText("退出登录", { exact: true }).click();
  await login("editor");
  await seed(["统一甲"]);
  await page.getByText("退出登录", { exact: true }).click();
  await login("reader");
  await page.getByRole("button", { name: /统一甲/ }).click();
  await page
    .getByRole("navigation", { name: "个人会话" })
    .getByRole("button", { name: "登录当前方案", exact: true })
    .click();
  await first.click();
  await expect(answer).toContainText("资料已更新");
  await expect(answer.locator("pre")).toHaveText("登录采用单点认证");
});
