import { test, expect } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";

import { join } from "node:path";

test("资料导入、版本、成员权限与安全阅读", async ({ page }) => {
  test.skip(!process.env.KH_DOCUMENT_TEST);
  const folder = test.info().outputPath("kh-doc-upload");
  await mkdir(join(folder, "资料", "规范"), { recursive: true });
  await writeFile(
    join(folder, "资料", "规范", "指南.md"),
    '# 接口说明\n\n中文🙂\n\n![外图](https://remote.invalid/track.png)\n\n<script>window.__executed=true</script>\n\n<img src="https://remote.invalid/raw">',
  );
  await writeFile(join(folder, "保留.md"), "# 保留内容");
  await writeFile(join(folder, "错误.txt"), "not md");
  const requests: string[] = [];
  page.on("request", (r) => {
    if (r.url().includes("remote.invalid")) requests.push(r.url());
  });
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const login = async (account: string) => {
    await page.getByLabel("账号").fill(account);
    await page
      .getByLabel("密码", { exact: true })
      .fill(process.env.KH_DEMO_PASSWORD!);
    await page.getByRole("button", { name: "登录", exact: true }).click();
    await page.getByRole("button", { name: /资料演示/ }).click();
  };
  await page.goto(process.env.KH_WEB_ORIGIN!);
  await login("editor");
  await expect(page.getByLabel("选择文件夹", { exact: true })).toBeEnabled();
  await page.getByLabel("选择文件夹", { exact: true }).setInputFiles(folder);
  await expect(
    page.getByText("资料/规范/指南.md", { exact: true }),
  ).toBeVisible();
  await expect(page.getByText(/仅支持/).first()).toBeVisible();
  await page.getByRole("button", { name: "确认导入" }).click();
  await expect(page.getByText("已生效", { exact: true })).toHaveCount(2, {
    timeout: 30000,
  });
  const open = () => page.getByRole("button", { name: /指南.md/ }).click();
  await open();
  await expect(page.getByRole("heading", { name: "接口说明" })).toBeVisible();
  await expect(page.getByText(/外图/)).toBeVisible();
  await expect(page.locator("article img, article script")).toHaveCount(0);
  expect(
    await page.evaluate(() => Reflect.get(window, "__executed")),
  ).toBeUndefined();
  expect(requests).toEqual([]);
  await page.getByLabel("上传新版本").setInputFiles({
    name: "新版.md",
    mimeType: "text/markdown",
    buffer: Buffer.from("# 新版说明"),
  });
  await expect(page.getByText("替换", { exact: true })).toBeVisible();
  await expect(page.getByText(/继续保留.*保留.md/)).toBeVisible();
  const accepted = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url().endsWith("/imports"),
  );
  await page.getByRole("button", { name: "确认导入" }).click();
  const submission = await accepted;
  expect(submission.status()).toBe(202);
  await expect(page.getByText("已生效", { exact: true })).toHaveCount(1, {
    timeout: 30000,
  });
  await expect(
    page.getByRole("button", { name: /指南\.md.*v2/ }),
  ).toBeVisible();
  await open();
  await expect(page.getByRole("heading", { name: "新版说明" })).toBeVisible();
  await page.getByText("退出登录").click();
  await login("reader");
  await open();
  await expect(
    page.getByText(/删除文档|上传新版本|选择文件夹|选择文件/),
  ).toHaveCount(0);
  const denied = await page.evaluate(async (url) => {
    const { csrf } = await (await fetch("/api/auth/csrf")).json();
    return (
      await fetch(url, {
        method: "POST",
        headers: { "x-csrf-token": csrf },
      })
    ).status;
  }, submission.url());
  expect(denied).toBe(403);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(() => document.body.scrollWidth),
  ).toBeLessThanOrEqual(390);
  await page.getByText("退出登录").click();
  await login("editor");
  await open();
  page.once("dialog", async (d) => {
    expect(d.message()).toContain("历史引用");
    await d.accept();
  });
  await page.getByText("删除文档").click();
  await expect(page.getByRole("button", { name: /指南.md/ })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /保留.md/ })).toBeVisible();
  expect(errors).toEqual([]);
});
