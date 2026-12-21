import { test, expect } from "@playwright/test";

test("登录、强制改密、项目选择与切换账号", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const password = process.env.KH_DEMO_PASSWORD!;
  const login = async (account: string, secret: string) => {
    await page.getByLabel("账号").fill(account);
    await page.getByLabel("密码", { exact: true }).fill(secret);
    await page.getByRole("button", { name: "登录", exact: true }).click();
  };
  const open = await page.goto(
    process.env.KH_WEB_ORIGIN || "http://127.0.0.1:13000",
  );
  expect(open?.status()).toBe(200);
  await expect(
    page.getByRole("heading", { name: "登录 KnowHub" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "登录", exact: true }),
  ).toBeEnabled();
  await login("lin", "wrong");
  await expect(page.locator("form").getByRole("alert")).toContainText(
    "账号或密码错误",
  );
  await login("lin", password);
  await expect(
    page.getByRole("heading", { name: "修改临时密码" }),
  ).toBeVisible();
  await page.getByLabel("当前密码").fill(password);
  await page.getByLabel("新密码", { exact: true }).fill(password + "a");
  await page.getByLabel("确认新密码").fill(password + "a");
  await page.getByRole("button", { name: "保存并继续" }).click();
  await expect(page.getByRole("heading", { name: "我的项目" })).toBeVisible();
  await expect(page.getByText("北辰计划")).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: /北辰计划/ }).click();
  await expect(
    page.getByRole("heading", { name: "北辰计划", exact: true, level: 1 }),
  ).toBeVisible();
  await expect(page.getByText("项目成员", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "返回项目列表" }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole("button", { name: /星图/ })).toBeVisible();
  expect(
    await page.evaluate(() => document.body.scrollWidth),
  ).toBeLessThanOrEqual(390);
  await page.getByRole("button", { name: /星图/ }).click();
  await expect(page.getByText("项目负责人", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "退出登录" }).click();
  await login("yu", password);
  await expect(page.getByText(/当前没有可访问的项目/)).toBeVisible();
  await expect(page.getByText(/北辰计划|星图/)).toHaveCount(0);
  await page.reload();
  await expect(page.getByText(/当前没有可访问的项目/)).toBeVisible();
  await expect(page.getByText(/北辰计划|星图/)).toHaveCount(0);
  expect(errors).toEqual([]);
});
