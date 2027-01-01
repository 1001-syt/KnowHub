import { test, expect } from "@playwright/test";

test.skip(!process.env.KH_DOCUMENT_TEST);
test("251 普通成员核对多条经验、配置和原文", async ({ page }) => {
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
  const names = ["复验甲", "复验乙"];
  await page.evaluate(async (names) => {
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
        "生产配置\nproduction login.timeout=" +
          (i ? 60 : 30) +
          "s\ntest login.timeout=90s",
      ];
      if (!i)
        docs.push(
          "类型：故障复盘\n现象：登录超时\n原因：连接池耗尽\n处理：扩容连接池\n条件：高峰",
          "类型：已解决工单\n现象：登录超时\n原因：证书变更\n处理：更新信任链\n条件：换证后",
        );
      const paths = docs.map((_, j) => "check251-" + j + ".md");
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
        if (keys.every(Boolean)) {
          await request(base + "/status", { key: keys[0], status: "active" });
          for (const key of keys.slice(1)) {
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
  await page.getByText("退出登录", { exact: true }).click();
  await login("reader");
  await page.getByRole("button", { name: "私人研究", exact: true }).click();
  const panel = page.getByRole("region", { name: "私人研究" });
  for (const name of names) await panel.getByLabel(name).check();
  async function ask(question: string) {
    await panel.getByLabel("研究问题").fill(question);
    await panel.getByRole("button", { name: "开始研究" }).click();
    await expect(panel.getByText("导出研究记录", { exact: true })).toBeVisible({
      timeout: 45000,
    });
  }
  await ask("登录超时有什么经验");
  await expect(panel.getByText(/这次故障更符合/)).toBeVisible();
  for (const [i, cause] of ["连接池耗尽", "证书变更"].entries()) {
    const incident = panel
      .locator("details")
      .filter({ hasText: "故障经验 " + (i + 1) });
    await expect(incident).toContainText(cause);
    const popup = page.waitForEvent("popup");
    await incident.getByRole("link").click();
    const original = await popup;
    await expect(original.locator("body")).toContainText(cause);
    await original.close();
  }
  await ask("比较生产 login.timeout 配置");
  for (const [i, name] of names.entries()) {
    const block = panel.locator("article section").filter({ hasText: name });
    const value = i ? "60s" : "30s";
    await expect(block).toContainText("文档记载值 " + value);
    await expect(block).toContainText("实际运行值未核实");
    await expect(block).not.toContainText("90s");
    await block.locator("summary").filter({ hasText: "行 2–2" }).click();
    await expect(block.locator("pre")).toHaveText(
      "production login.timeout=" + value,
    );
    const popup = page.waitForEvent("popup");
    await block.getByRole("link", { name: "核对引用" }).click();
    const source = await popup;
    await expect(source.locator("body")).toContainText(
      "production login.timeout=" + value,
    );
    await source.close();
  }
});
