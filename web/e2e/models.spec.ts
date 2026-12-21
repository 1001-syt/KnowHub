import { test, expect } from "@playwright/test";
test("51 管理员模型配置", async ({ page }) => {
  page.setDefaultTimeout(6500);

  test.skip(!process.env.KH_DOCUMENT_TEST);
  const login = async (name: string) => {
    await page.goto(process.env.KH_WEB_ORIGIN!);
    await page.getByLabel("账号").fill(name);
    await page
      .getByLabel("密码", { exact: true })
      .fill(process.env.KH_DEMO_PASSWORD!);
    await page.getByRole("button", { name: "登录", exact: true }).click();
    await expect(page.getByText("我的项目")).toBeVisible();
  };
  await login("yu");
  await expect(page.getByText("模型配置")).toHaveCount(0);
  expect(
    (
      await page.request.get(process.env.KH_WEB_ORIGIN + "/api/admin/models")
    ).status(),
  ).toBe(403);
  await page.getByText("退出登录").click();
  await expect(page.getByLabel("账号")).toBeVisible();
  await login("manager");
  await page.getByText("模型配置").click();
  const secret = crypto.randomUUID();
  for (let i = 1; i <= 2; i++) {
    await page.getByLabel("API 密钥").fill(secret);
    await page.getByText("保存新版本").click();
    await expect(page.getByText(/\*{8}/)).toHaveCount(i + 1);
    await expect(page.getByLabel("API 密钥")).toHaveValue("");
    await expect(
      page.getByText("启用", { exact: true }).first(),
    ).toBeDisabled();
    await page.getByRole("button", { name: "测试连接" }).first().click();
    await page.getByText("启用", { exact: true }).first().click();
    await expect(page.locator("article").first()).toContainText("已启用");
  }
  expect(await page.content()).not.toContain(secret);
  expect(JSON.stringify(await page.context().storageState())).not.toContain(
    secret,
  );
  expect(
    await page.evaluate(() => JSON.stringify(sessionStorage)),
  ).not.toContain(secret);
});
