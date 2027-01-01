import { test, expect, Page } from "@playwright/test";
test.skip(!process.env.KH_DOCUMENT_TEST);
async function enter(page: Page, user: string) {
  page.setDefaultTimeout(12000);
  if (user === "reader") await page.goto(process.env.KH_WEB_ORIGIN!);
  await page.getByLabel("账号", { exact: true }).fill(user);
  await page
    .getByLabel("密码", { exact: true })
    .fill(process.env.KH_DEMO_PASSWORD!);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  await page.getByRole("button", { name: /引用测试/ }).click();
  await page.getByText("项目知识与依据", { exact: true }).click();
}
async function upload(page: Page, docs: Record<string, string>) {
  await page.evaluate(async (docs) => {
    const csrf = (await (await fetch("/api/auth/csrf")).json()).csrf;
    const pid = (await (await fetch("/api/projects")).json()).find(
      (p: { name: string }) => p.name === "引用测试",
    ).id;
    const form = new FormData();
    for (const [path, text] of Object.entries(docs))
      form.append("files", new File([text], path, { type: "text/markdown" }));
    form.append("paths", JSON.stringify(Object.keys(docs)));
    for (const suffix of ["/preview", ""]) {
      const r = await fetch("/api/projects/" + pid + "/imports" + suffix, {
        method: "POST",
        body: form,
        headers: { "X-CSRF-Token": csrf },
      });
      if (!r.ok) throw Error(String(r.status));
      if (suffix) form.append("token", (await r.json()).token);
    }
  }, docs);
}
test("279 审核权限与依据", async ({ page }) => {
  test.setTimeout(90000);
  await enter(page, "reader");
  await expect(page.getByText("提取审核", { exact: true })).toHaveCount(0);
  await page.getByText("退出登录", { exact: true }).click();
  await enter(page, "editor");
  await upload(page, { "case279.md": "用户反馈登录超时。" });
  await page.getByText("提取审核", { exact: true }).click();
  const entry = page
    .locator("article")
    .filter({ hasText: "case279.md" })
    .last();
  await expect(entry).toBeVisible({ timeout: 45000 });
  await entry.getByLabel("根因", { exact: true }).fill("无依据");
  await entry.getByLabel("审核理由").fill("核对原行");
  await entry.getByText("批准候选").click();
  await expect(page.getByText(/缺少直接原文/)).toBeVisible();
  await entry.getByLabel("根因", { exact: true }).fill("");
  await entry.getByText("留待核实").click();
  await expect(entry).toContainText("待核实");
});
