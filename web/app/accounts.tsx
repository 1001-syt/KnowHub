import { useState, useEffect } from "react";
import { api } from "./client";
export type Account = {
  id: number;
  account: string;
  active: boolean;
  must_change: boolean;
};
export default function Accounts({ me }: { me: number }) {
  const [users, list] = useState<Account[]>([]);
  const [target, reset] = useState<Account>();
  const [busy, wait] = useState(false);
  const [notice, tell] = useState("");
  const [error, fail] = useState("");
  async function run(path = "", body?: object, message = "") {
    wait(true);
    fail("");
    tell("");
    try {
      if (body) {
        await api("/admin/users" + path, body);
        reset(undefined);
        tell(message);
      }
      list(await api<Account[]>("/admin/users"));
    } catch (e) {
      fail(
        e === 409
          ? "账号重复、密码未变化或该账号是最后一位有效负责人。"
          : e === 422
            ? "请检查账号格式和密码长度。"
            : "操作失败，请刷新后重试。",
      );
    } finally {
      wait(false);
    }
  }
  useEffect(() => {
    void run();
  }, []);
  return (
    <section className="guide">
      <h2>团队账号</h2>
      <p>
        账号可使用字母、数字和 _.@-，临时密码为 12 至 128 位，首次登录需修改。
      </p>
      <form
        key={target?.id || 0}
        onSubmit={(e) => {
          e.preventDefault();
          const form = e.currentTarget;
          const data = Object.fromEntries(new FormData(form));
          form.reset();
          void run(
            target ? "/" + target.id + "/reset" : "",
            data,
            target
              ? "已重置密码，请通知 " + target.account + " 重新登录。"
              : "已创建账号 " + data.account,
          );
        }}
      >
        {target ? (
          <strong>重置 {target.account} 的密码将撤销所有登录。</strong>
        ) : (
          <label>
            新账号
            <input name="account" maxLength={64} required autoComplete="off" />
          </label>
        )}
        <label>
          {target ? "新临时密码" : "临时密码"}
          <input
            type="password"
            name="password"
            minLength={12}
            maxLength={128}
            required
            autoComplete="new-password"
          />
        </label>
        <button className="primary" disabled={busy}>
          {target ? "确认重置" : "创建账号"}
        </button>
        {target && (
          <button
            type="button"
            className="quiet"
            onClick={() => reset(undefined)}
          >
            取消
          </button>
        )}
      </form>
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {users.map((u) => (
        <div key={u.id} className="record">
          <strong>{u.account}</strong>
          <span className="tag">
            {!u.active ? "已停用" : u.must_change ? "待改密" : "正常"}
          </span>
          {u.active && me !== u.id && (
            <>
              <button
                disabled={busy}
                className="quiet"
                onClick={() => {
                  reset(u);
                  tell("");
                  fail("");
                  document
                    .querySelector(".management form")
                    ?.scrollIntoView({ block: "center" });
                }}
              >
                重置密码
              </button>
              <button
                disabled={busy}
                className="quiet danger"
                onClick={() => {
                  if (
                    confirm(
                      "停用 " +
                        u.account +
                        " 将立即撤销登录和访问权限，确认停用？",
                    )
                  )
                    void run(
                      "/" + u.id + "/disable",
                      {},
                      "已停用账号 " + u.account,
                    );
                }}
              >
                停用账号
              </button>
            </>
          )}
        </div>
      ))}
    </section>
  );
}
