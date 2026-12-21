import { test, expect, type Page } from "@playwright/test";
test.skip(!process.env.KH_DOCUMENT_TEST);
test.setTimeout(120000);
const password = process.env.KH_DEMO_PASSWORD!;
const button = (p: Page, name: string | RegExp) =>
  p.getByRole("button", { name, exact: typeof name === "string" });
async function login(p: Page, account: string, pass = password) {
  await p.goto(process.env.KH_WEB_ORIGIN!);
  await p.getByLabel("账号", { exact: true }).fill(account);
  await p.getByLabel("密码", { exact: true }).fill(pass);
  await button(p, "登录").click();
}
async function enter(p: Page, title: string) {
  await button(p, new RegExp(title)).click();
  await expect(p.getByRole("heading", { name: "新人导览" })).toBeVisible();
}
async function upload(p: Page, body: string, mode = "新增") {
  await p.getByLabel("选择文件", { exact: true }).setInputFiles({
    name: "路线.md",
    mimeType: "text/markdown",
    buffer: Buffer.from(body),
  });
  await expect(p.getByText(mode, { exact: true })).toBeVisible();
  await button(p, "确认导入").click();
}
const input = (p: Page) => p.getByLabel("向当前项目提问");
async function ask(p: Page, q: string) {
  await input(p).fill(q);
  await button(p, "继续提问").click();
}
const ready = (p: Page, text: string) =>
  expect(p.locator(".guideGrid")).toContainText(text, { timeout: 20000 });
const answers = (p: Page, n: number) =>
  expect(p.locator(".response")).toHaveCount(n, { timeout: 20000 });
test("73 个人历史、刷新、停止和重试", async ({ page: p, browser }) => {
  await login(p, "editor");
  await enter(p, "会话测试");
  await upload(p, "# 说明\n\n背景：天枢 北岸");
  await ready(p, "北岸");
  let count = 0;
  p.on("request", (r) => {
    if (r.url().endsWith("/questions")) count++;
  });
  await input(p).fill("天枢私有问题");
  await p.locator(".ask form").evaluate((f: HTMLFormElement) => {
    f.requestSubmit();
    f.requestSubmit();
  });
  await answers(p, 1);
  expect(count).toBe(1);
  await ask(p, "天枢在哪里");
  await answers(p, 2);
  const acceptedAt = Date.now();
  await ask(p, "天枢等待停止");
  await expect(button(p, "停止生成")).toBeVisible();
  console.log("提交至可停止生成（毫秒）", Date.now() - acceptedAt);
  await p.reload();
  await button(p, "停止生成").click();
  await expect(p.getByText("已停止生成。")).toBeVisible();
  await ask(p, "天枢重试样本73");
  await expect(p.locator(".ask")).toContainText("模型密钥无效", {
    timeout: 15000,
  });
  await button(p, "重试问题").last().click();
  await answers(p, 3);
  await p.reload();
  await answers(p, 3);
  await button(p, "新会话").click();
  await answers(p, 0);
  await button(p, /天枢私有问题/).click();
  await answers(p, 3);
  const path = await p.evaluate(() => location.hash);
  const other = await browser.newPage();
  await login(other, "reader");
  await enter(other, "会话测试");
  await expect(other.locator(".ask")).toContainText("暂无个人会话");
  await expect(other.locator("body")).not.toContainText("天枢私有问题");
  expect(path).toContain("chat");
  await other.close();
});

async function removeDoc(p: Page) {
  await button(p, /路线.md/)
    .first()
    .click();
  p.once("dialog", (d) => d.accept());
  await button(p, "删除文档").click();
  await expect(p.getByText(/暂无有效资料/)).toBeVisible({ timeout: 12000 });
}
async function source(
  p: Page,
  status: string,
  text: string,
  version = 1,
  index = 0,
) {
  await p
    .locator(".response")
    .nth(index)
    .getByRole("button", { name: "查看原文 1" })
    .click();
  const dialog = p.getByRole("dialog");
  await expect(dialog).toContainText("路线.md · v" + version);
  await expect(dialog).toContainText(status);
  await expect(dialog.locator("mark").last()).toContainText(text);
  await button(p, "收起原文").click();
}
test("74 历史版本和重复标题", async ({ page: p }) => {
  await login(p, "editor");
  await enter(p, "引用测试");
  await upload(p, "# 说明\n\n普通段落\n\n# 说明\n\n背景：天枢 北岸🙂");
  await ready(p, "北岸");
  await ask(p, "天枢");
  await answers(p, 1);
  const req = p.waitForRequest((r) => r.url().includes("/jobs/references/"));
  await source(p, "第 7 行", "北岸🙂");
  const url = (await req).url();
  expect((await p.request.get(url.replace(/[^/]+$/, "1"))).status()).toBe(404);
  await upload(p, "# 新版\n\n背景：天枢 南岸", "替换");
  await ready(p, "南岸");
  await source(p, "已有更新", "北岸🙂");
  await removeDoc(p);
  await p.reload();
  await answers(p, 1);
  await source(p, "已删除", "北岸🙂");
});

async function createUser(p: Page, name: string) {
  await p.getByLabel("新账号").fill(name);
  await p.getByLabel("临时密码", { exact: true }).fill(password);
  await button(p, "创建账号").click();
  await expect(p.getByText("已创建账号 " + name)).toBeVisible();
}
async function change(p: Page, pass = password) {
  await p.getByLabel("当前密码").fill(pass);
  await p.getByLabel("新密码", { exact: true }).fill(pass + "x");
  await p.getByLabel("确认新密码").fill(pass + "x");
  await button(p, "保存并继续").click();
  await expect(p.getByRole("heading", { name: "我的项目" })).toBeVisible();
}
test("75 账号管理与令牌撤销", async ({ page: p, browser }) => {
  await login(p, "manager");
  await button(p, "账号管理").click();
  await createUser(p, "member75");
  const q = await browser.newPage();
  await login(q, "member75");
  await change(q);
  await q.goto(process.env.KH_WEB_ORIGIN! + "/#/admin/accounts");
  await q.reload();
  await expect(q.getByText("无系统管理权限。")).toBeVisible();
  await expect(button(q, "账号管理")).toHaveCount(0);
  expect(
    (
      await q.request.get(
        "/api/admin/users".replace("/api", process.env.KH_WEB_ORIGIN! + "/api"),
      )
    ).status(),
  ).toBe(403);
  const row = p.locator(".record").filter({ hasText: "member75" });
  await row.getByText("重置密码").click();
  await p.getByLabel("新临时密码").fill(password + "r");
  await button(p, "确认重置").click();
  await expect(p.getByText(/已重置密码/)).toBeVisible();
  expect(
    (await q.request.get(process.env.KH_WEB_ORIGIN + "/api/auth/me")).status(),
  ).toBe(401);
  await login(q, "member75", password + "r");
  await change(q, password + "r");
  p.once("dialog", (d) => d.accept());
  await row.getByText("停用账号").click();
  await expect(row).toContainText("已停用");
  await q.reload();
  await expect(q.getByText("登录 KnowHub")).toBeVisible();
  const data = await (
    await p.request.get(process.env.KH_WEB_ORIGIN + "/api/admin/users")
  ).json();
  expect(Object.keys(data[0]).sort()).toEqual([
    "account",
    "active",
    "id",
    "must_change",
  ]);
  await q.close();
});

async function createProject(p: Page, name: string, owner: string) {
  await button(p, "项目管理").click();
  await p.getByLabel("项目名称").fill(name);
  await p.getByLabel("项目简介").fill("新人资料");
  await p.getByLabel("首位负责人").selectOption({ label: owner });
  const created = p.waitForResponse(
    (r) =>
      r.url().endsWith("/admin/projects") && r.request().method() === "POST",
  );
  await button(p, "创建项目").click();
  const { id } = await (await created).json();
  await expect(p.getByText("项目已创建")).toBeVisible();
  return id as number;
}
test("76 项目元数据与负责人保护", async ({ page: p }) => {
  await login(p, "manager");
  const id = await createProject(p, "港口76", "editor");
  const url = process.env.KH_WEB_ORIGIN + "/api/projects/" + id;
  expect((await p.request.get(url + "/documents")).status()).toBe(403);
  expect((await p.request.get(url + "/guide")).status()).toBe(403);
  const row = p.locator(".projectAdmin").filter({ hasText: "港口76" });
  await row.getByText("编辑项目").click();
  await p.getByLabel("项目名称").fill("港口76新版");
  await p.getByLabel("项目简介").fill("新说明");
  await button(p, "保存修改").click();
  await expect(row).toContainText("新说明");
  p.on("dialog", (d) => d.accept());
  await row.getByText("移除 editor").click();
  await expect(p.getByText(/至少保留一名/)).toBeVisible();
  await row.getByLabel("新增负责人").selectOption({ label: "manager" });
  await row.getByText("指定负责人").click();
  await expect(p.locator(".cards")).toContainText("港口76新版");
  await expect(p.locator(".cards")).toContainText("项目负责人");
  await row.getByText("移除 editor").click();
  await expect(row.getByText("移除 editor")).toHaveCount(0);
  expect((await p.request.get(url + "/guide")).status()).toBe(200);
});

async function grant(p: Page, who: string) {
  await button(p, "成员管理").click();
  await p.getByLabel("选择普通成员").selectOption({ label: who });
  await button(p, "添加成员").click();
  await expect(p.getByText("已添加成员 " + who)).toBeVisible();
}
async function revoke(p: Page, who: string) {
  p.once("dialog", async (d) => {
    expect(d.message()).toContain("立即失效");
    await d.accept();
  });
  await button(p, "移除成员 " + who).click();
  await expect(p.getByText("已移除成员 " + who)).toBeVisible();
}
const apiUrl = (path: string) => process.env.KH_WEB_ORIGIN + "/api" + path;
test("77 跨项目成员管理和旧链接", async ({ page: p, browser }) => {
  await login(p, "manager");
  const id = await createProject(p, "项目77", "editor");
  const other = (
    await (await p.request.get(apiUrl("/admin/projects"))).json()
  ).find((v: { name: string }) => v.name === "远航");
  const a = await browser.newPage();
  await login(a, "editor");
  await enter(a, "项目77");
  expect(
    (
      await a.request.get(apiUrl("/projects/" + other.id + "/candidates"))
    ).status(),
  ).toBe(403);
  await upload(a, "# 说明\n\n背景：天枢 北岸");
  await ready(a, "北岸");
  await grant(a, "reader");
  const b = await browser.newPage();
  await login(b, "reader");
  await enter(b, "项目77");
  await ready(b, "北岸");
  await expect(button(b, "成员管理")).toHaveCount(0);
  const path = "/projects/" + id;
  expect((await b.request.get(apiUrl(path + "/members"))).status()).toBe(403);
  const link = b.url();
  const doc = (
    await (await b.request.get(apiUrl(path + "/documents"))).json()
  )[0];
  await revoke(a, "reader");
  for (const suffix of ["/documents/" + doc.id, "/guide", "/conversations"]) {
    expect((await b.request.get(apiUrl(path + suffix))).status()).toBe(403);
  }
  await b.goto(link);
  await b.reload();
  await expect(b.getByRole("heading", { name: "我的项目" })).toBeVisible();
  await expect(b.locator("body")).not.toContainText("北岸");
  await a.close();
  await b.close();
});

test("78 空状态、资料变化、服务中断和撤权", async ({ page: p, browser }) => {
  await login(p, "manager");
  await createProject(p, "项目78", "editor");
  const a = await browser.newPage(),
    b = await browser.newPage();
  await login(b, "yu");
  await expect(b.getByText(/当前没有可访问的项目/)).toBeVisible();
  await login(a, "editor");
  await enter(a, "项目78");
  await expect(a.getByText(/暂无有效资料/)).toBeVisible();
  await grant(a, "yu");
  await b.reload();
  await enter(b, "项目78");
  await expect(b.getByText(/请等待负责人/)).toBeVisible();
  await upload(a, "# 天枢\n\n背景：天枢 北岸");
  await ready(b, "北岸");
  await upload(a, "   \n\n", "替换");
  await expect(a.getByText(/已有版本继续使用/)).toBeVisible({ timeout: 13000 });
  await b.route("**/questions", (r) => r.fulfill({ status: 502, json: {} }), {
    times: 1,
  });
  await ask(b, "天枢私密78");
  await expect(input(b)).toHaveValue("天枢私密78");
  await expect(b.locator(".ask")).toContainText("服务暂时不可用");
  await button(b, "继续提问").click();
  await answers(b, 1);
  await ask(b, "天枢等待停止");
  await expect(button(b, "停止生成")).toBeVisible();
  await upload(a, "# 新版\n\n背景：天枢 南岸", "替换");
  await expect(b.locator(".ask")).toContainText("资料已更新", {
    timeout: 20000,
  });
  await ready(b, "南岸");
  await expect(button(b, /路线.md.*v2/)).toBeVisible();
  await b.locator(".response button").click();
  await expect(b.getByRole("dialog")).toContainText("北岸");
  const old = b.url();
  expect(
    (await b.request.get(apiUrl("/projects"))).headers()["cache-control"],
  ).toContain("no-store");
  expect(
    await b.evaluate(() => [
      JSON.stringify(localStorage),
      JSON.stringify(sessionStorage),
    ]),
  ).toEqual(["{}", "{}"]);
  await revoke(a, "yu");
  await expect(b.getByText(/访问权限已变化/)).toBeVisible({ timeout: 9000 });
  await expect(b.locator("body")).not.toContainText(/北岸|南岸|天枢私密78/);
  await b.goto(old);
  await b.reload();
  await expect(b.getByText(/当前没有可访问的项目/)).toBeVisible();
  await expect(b.locator("body")).not.toContainText(/北岸|南岸|天枢私密78/);
  await b.goBack();
  await expect(b.locator("body")).not.toContainText(/北岸|南岸|天枢私密78/);
  await a.close();
  await b.close();
});

test("79 审计投影、运行状态及敏感信息", async ({ page: p, browser }) => {
  await login(p, "manager");
  await button(p, "账号管理").click();
  await createUser(p, "audit79");
  await createProject(p, "项目79", "editor");
  const a = await browser.newPage();
  await login(a, "editor");
  await enter(a, "项目79");
  await grant(a, "audit79");
  await upload(a, "# 记录\n\n背景：天枢 北岸 PRIVATE-DOC-79");
  await ready(a, "北岸");
  await ask(a, "天枢重试样本79-PRIVATE-QUESTION-79");
  await expect(a.locator(".ask")).toContainText("模型密钥无效", {
    timeout: 15000,
  });
  await upload(a, "  \n", "替换");
  await expect(a.getByText(/已有版本继续使用/)).toBeVisible({ timeout: 12000 });
  await revoke(a, "audit79");
  await removeDoc(a);
  await button(p, "模型配置").click();
  await p.getByLabel("API 密钥").fill("TEST-KEY-79");
  await button(p, "保存新版本").click();
  await expect(p.getByText(/\*{8}/).first()).toBeVisible();
  await expect(p.getByLabel("API 密钥")).toHaveValue("");
  await button(p, "运行与审计").click();
  await expect(p.locator(".operations")).toContainText("问答");
  await expect(p.locator(".operations")).toContainText("文件解析失败");
  await expect(p.locator(".operations")).toContainText("已启用");
  const path = apiUrl("/admin/operations");
  expect((await a.request.get(path)).status()).toBe(403);
  const data = await (await p.request.get(path)).json();
  for (const action of [
    "project.create",
    "user.create",
    "member.add",
    "member.remove",
    "document.publish",
    "document.delete",
    "model.create",
    "document.failed",
  ]) {
    expect(data.events).toContainEqual(
      expect.objectContaining({
        action,
        actor: expect.any(String),
        time: expect.any(String),
        target: expect.any(Number),
        result: expect.any(String),
      }),
    );
  }
  const raw = JSON.stringify(data);
  for (const marker of [
    "PRIVATE-DOC-79",
    "PRIVATE-QUESTION-79",
    "TEST-KEY-79",
    password,
    ...(await p.context().cookies()).map((c) => c.value),
  ])
    expect(raw.includes(marker)).toBeFalsy();
  await a.close();
});

test("80 管理员、负责人和新人完整流程", async ({ page: p, browser }) => {
  await login(p, "manager");
  await button(p, "账号管理").click();
  await createUser(p, "lead80");
  await createUser(p, "new80");
  const id = await createProject(p, "远洋80", "lead80");
  const a = await browser.newPage();
  await login(a, "lead80");
  await change(a);
  await enter(a, "远洋80");
  await upload(
    a,
    "# 航线\n\n背景：天枢 北岸\n目标：缩短等待\n进展：2026 年完成测试\n决策：试运行",
  );
  await ready(a, "北岸");
  await grant(a, "new80");
  const b = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await login(b, "new80");
  await change(b);
  await enter(b, "远洋80");
  await ready(b, "北岸");
  await expect(b.locator(".guideGrid h3")).toHaveCount(6);
  await expect(
    b.getByRole("heading", { name: "项目问答 · 远洋80", exact: true }),
  ).toBeVisible();
  await b.locator(".guideGrid .ref").first().click();
  await expect(b.locator("mark").last()).toContainText("北岸");
  await button(b, "收起原文").click();
  await b.locator(".prompts button").first().click();
  await answers(b, 1);
  await source(b, "航线", "北岸");
  await upload(a, "# 航线二\n\n背景：天枢 南岸", "替换");
  await ready(b, "南岸");
  await expect(b.locator(".guideGrid")).not.toContainText("北岸");
  await source(b, "已有更新", "北岸");
  await ask(b, "天枢重试样本80");
  await expect(b.locator(".ask")).toContainText("模型密钥无效", {
    timeout: 15000,
  });
  await answers(b, 1);
  await button(b, "重试问题").click();
  await answers(b, 2);
  await expect(b.locator(".response").last()).toContainText("南岸");
  await source(b, "航线二", "南岸", 2, 1);
  await removeDoc(a);
  await expect(b.getByText(/暂无有效资料/)).toBeVisible({ timeout: 10000 });
  await expect(b.locator(".guideGrid,.prompts")).toHaveCount(0);
  await b.reload();
  await answers(b, 2);
  await source(b, "已删除", "北岸");
  await source(b, "已删除", "南岸", 2, 1);
  const cid = b.url().split("/").pop();
  const path = apiUrl(
    "/projects/" + id + "/conversations/" + cid + "/messages",
  );
  expect((await a.request.get(path)).status()).toBe(404);
  const turns = await (await b.request.get(path)).json();
  expect(
    turns.map((t: { state: string; revision: number }) => [
      t.state,
      t.revision,
    ]),
  ).toEqual([
    ["succeeded", 1],
    ["failed", 2],
    ["succeeded", 2],
  ]);
  expect(await b.evaluate(() => document.body.scrollWidth)).toBeLessThanOrEqual(
    390,
  );
  await a.close();
  await b.close();
});
