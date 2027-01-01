import { test, expect } from "@playwright/test";
test.skip(!process.env.KH_DOCUMENT_TEST);
test("231 私人研究显式选择项目，返回普通项目清空范围", async ({ page }) => {
  await page.goto(process.env.KH_WEB_ORIGIN!);
  await page.getByLabel("账号", { exact: true }).fill("editor");
  await page
    .getByLabel("密码", { exact: true })
    .fill(process.env.KH_DEMO_PASSWORD!);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  const open = page.getByRole("button", { name: "私人研究", exact: true });
  await open.click();
  const panel = page.getByRole("region", { name: "私人研究" });
  await panel.getByLabel("资料演示").check();
  await panel.getByLabel("会话测试").check();
  await expect(panel.getByRole("status")).toContainText("资料演示");
  await expect(panel.getByRole("status")).not.toContainText("引用测试");
  await panel.getByRole("checkbox", { name: "引用测试" }).check();
  const target = panel.getByLabel("目标项目");
  await target.selectOption({ label: "引用测试" });
  await panel.getByRole("checkbox", { name: "引用测试" }).uncheck();
  await expect(target).toHaveValue("");
  await panel.getByLabel("研究问题").fill("login");
  const queued = page.waitForResponse(
    (r) =>
      r.request().method() === "POST" && /\/research\/\d+\/run$/.test(r.url()),
    { timeout: 12000 },
  );
  await panel.getByRole("button", { name: "开始研究" }).click();
  expect((await queued).status()).toBe(202);
  await expect(panel.getByText("导出研究记录", { exact: true })).toBeVisible({
    timeout: 60000,
  });
  await expect(panel.getByText("复用建议")).toHaveCount(0);
  await expect(panel.getByText("实现方式", { exact: true })).toHaveCount(2);
  await panel.getByRole("button", { name: "返回普通项目" }).click();
  await open.click();
  await expect(panel.getByRole("checkbox", { checked: true })).toHaveCount(0);
  await panel.getByRole("button", { name: "返回普通项目" }).click();
  await page.getByRole("button", { name: /资料演示/ }).click();
  await expect(
    page.getByRole("heading", { name: "资料演示", exact: true }),
  ).toBeVisible();
  await expect(panel).toHaveCount(0);
  await page.getByText("项目知识与依据", { exact: true }).click();
  const kb = page.getByRole("region", { name: "项目知识与依据" });
  await kb.getByLabel("模块或对象").fill("login");
  await kb.getByLabel("核对问题").fill("何时上线");
  await kb.getByRole("button", { name: "核对依据" }).click();
  await expect(kb).toContainText("进度缺少日期和状态");
});
