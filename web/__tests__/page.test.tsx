import { render, screen } from "@testing-library/react";
import "@testing-library/jest-dom";
import Page from "../app/page";

test("登录表单没有注册入口", async () => {
  global.fetch = jest.fn().mockResolvedValue({ status: 401, ok: false });
  render(<Page />);
  expect(
    await screen.findByRole("heading", { name: "登录 KnowHub" }),
  ).toBeVisible();
  expect(screen.getByLabelText("账号")).toBeRequired();
  expect(screen.getByLabelText("密码")).toHaveAttribute("type", "password");
  expect(screen.queryByText("注册")).toBeNull();
});

test("空项目不显示工作区", async () => {
  global.fetch = jest
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => ({ account: "lin", must_change: false }),
    })
    .mockResolvedValueOnce({ ok: true, json: async () => [] });
  render(<Page />);
  expect(await screen.findByText(/当前没有可访问的项目/)).toBeVisible();
  expect(screen.getByRole("button", { name: "退出登录" })).toBeEnabled();
});
