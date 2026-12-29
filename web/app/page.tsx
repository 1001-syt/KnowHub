"use client";
import Knowledge from "./knowledge";
import Research from "./research";
import Management from "./management";
import { api } from "./client";
import Published from "./published";
import Guide from "./guide";
import Members from "./members";
import Timeline from "./timeline";
import { RepositoryAccess } from "./repository";
import SourceManagement from "./source-management";
import Documents from "./documents";
import { useState, useEffect, useRef, type FormEvent } from "react";
import {
  LayersIcon,
  ArrowRightIcon,
  ExitIcon,
  ArrowLeftIcon,
  ArchiveIcon,
} from "@radix-ui/react-icons";

type Person = {
  admin: boolean;
  id: number;
  account: string;
  must_change: boolean;
};
type Project = {
  status: string;
  id: number;
  name: string;
  description: string;
  role: "owner" | "member";
};
type State = { person: Person; projects: Project[]; selected?: Project };
const role = (p: Project) => (p.role === "owner" ? "项目负责人" : "项目成员");

function Brand() {
  return (
    <div className="brand">
      <LayersIcon width={27} height={27} />
      KnowHub
    </div>
  );
}

function Cover() {
  return (
    <aside>
      <Brand />
      <svg viewBox="0 0 380 248" aria-hidden="true" className="illustration">
        <g fill="none" stroke="#85c5b9" strokeWidth="1">
          {[0, 1, 2, 3, 4, 5, 6].map((i) => (
            <path
              key={i}
              transform={"translate(0 " + i * 9 + ")"}
              d="M45 77L183 22Q191 19 199 22L335 77Q342 80 335 83L199 138Q191 141 183 138L45 83Q38 80 45 77Z"
              fill={i === 0 ? "#175957" : "none"}
            />
          ))}
          <path d="M190 80V230M67 79H312" strokeDasharray="3 6" />
          <ellipse
            cx="190"
            cy="101"
            rx="182"
            ry="58"
            transform="rotate(-22 190 101)"
          />
          <path
            d="M109 54L190 88L267 54M190 88V17"
            stroke="#dbf09d"
            strokeWidth="2"
          />
        </g>
        {[
          [109, 54],
          [190, 88],
          [267, 54],
          [190, 17],
          [347, 65],
          [51, 183],
        ].map(([x, y]) => (
          <circle key={x + "-" + y} cx={x} cy={y} r="5" fill="#dbf09d" />
        ))}
      </svg>
      <div>
        <p className="eyebrow">项目知识库</p>
        <h2>从这里，了解项目。</h2>
      </div>
    </aside>
  );
}
export default function Page() {
  const [state, setState] = useState<State | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const version = useRef(0);
  const person = state?.person;
  const selected = state?.selected;
  const [revision, update] = useState<number>();
  function expired() {
    setState(null);
    history.replaceState(null, "", location.pathname);
    void refresh(undefined, true);
  }
  async function refresh(id?: number, lost = false) {
    const v = ++version.current;
    setBusy(true);
    setError("");
    try {
      const person = await api<Person>("/auth/me");
      const projects = person.must_change
        ? []
        : await api<Project[]>("/projects");
      if (v !== version.current) return;
      const selected = projects.find((p) => p.id === id);
      if (!selected) update(undefined);
      if (lost) setError("项目访问权限已变化，请重新选择。");
      const adminPage = location.hash.startsWith("#/admin/") && !id;
      if (adminPage && !person.admin) setError("无系统管理权限。");
      if (
        !(adminPage && person.admin) &&
        (!selected || location.hash.split("/")[1] !== String(selected.id))
      )
        history.replaceState(
          null,
          "",
          selected ? "#/" + selected.id : location.pathname,
        );
      setState({ person, projects, selected });
      if (id && !selected) setError("项目访问权限已变化，请重新选择。");
    } catch (e) {
      if (v !== version.current) return;
      setState(null);
      if (e === 401 && lost) setError("登录已失效，请重新登录。");
      if (e !== 401) setError("暂时无法连接服务，请稍后重试。");
    } finally {
      if (v === version.current) setBusy(false);
    }
  }
  useEffect(() => {
    void refresh(Number(location.hash.split("/")[1]) || undefined);
    window.addEventListener("kh-expired", expired);
    const reset = () => {
      setState(null);
      void refresh();
    };
    const onShow = (e: PageTransitionEvent) => {
      if (e.persisted) reset();
    };
    const channel =
      typeof BroadcastChannel !== "undefined"
        ? new BroadcastChannel("kh-account")
        : null;
    if (channel) channel.onmessage = reset;
    window.addEventListener("pageshow", onShow);
    return () => {
      version.current++;
      window.removeEventListener("kh-expired", expired);
      channel?.close();
      window.removeEventListener("pageshow", onShow);
    };
  }, []);
  async function action(kind: "login" | "logout" | "password", body: object) {
    const v = ++version.current;
    setBusy(true);
    setError("");
    try {
      await api("/auth/" + kind, body);
      if (v !== version.current) return;
      history.replaceState(null, "", location.pathname);
      setState(null);
      if (typeof BroadcastChannel !== "undefined") {
        const channel = new BroadcastChannel("kh-account");
        channel.postMessage("refresh");
        channel.close();
      }
      if (kind !== "logout") await refresh();
    } catch (e) {
      if (v !== version.current) return;
      if (e === 401 && kind !== "login") setState(null);
      setError(
        e === 429
          ? "登录过于频繁，请一分钟后再试。"
          : e === 401
            ? kind === "login"
              ? "账号或密码错误。"
              : "登录已过期，请重新登录。"
            : kind === "password" && e === 403
              ? "请检查当前密码，并使用不同的新密码。"
              : "操作失败，请检查网络后重试。",
      );
    } finally {
      if (v === version.current) setBusy(false);
    }
  }
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    if (person) {
      if (data.get("new_password") !== data.get("confirm")) {
        setError("两次输入的新密码不一致。");
        return;
      }
      void action("password", {
        old_password: data.get("old_password"),
        new_password: data.get("new_password"),
      });
    } else
      void action("login", {
        account: data.get("account"),
        password: data.get("password"),
      });
  }
  const logout = (
    <button
      className="quiet"
      disabled={busy}
      onClick={() => action("logout", {})}
    >
      <ExitIcon />
      退出登录
    </button>
  );
  const alert = error && <p role="alert">{error}</p>;
  if (!state || person?.must_change)
    return (
      <main className="entry">
        <div className="panel">
          <Cover />
          <section key={person?.id ?? "login"}>
            {person ? (
              <>
                <h1>修改临时密码</h1>
                <p>账号 {person.account} · 请设置 12 至 128 位新密码。</p>
              </>
            ) : (
              <>
                <h1>登录 KnowHub</h1>
                <p>使用管理员分配的团队账号登录。</p>
              </>
            )}
            <form onSubmit={submit}>
              {person ? (
                <>
                  <label>
                    当前密码
                    <input
                      name="old_password"
                      type="password"
                      required
                      autoComplete="current-password"
                    />
                  </label>
                  <label>
                    新密码
                    <input
                      name="new_password"
                      minLength={12}
                      maxLength={128}
                      type="password"
                      required
                      autoComplete="new-password"
                    />
                  </label>
                  <label>
                    确认新密码
                    <input
                      name="confirm"
                      type="password"
                      required
                      autoComplete="new-password"
                    />
                  </label>
                </>
              ) : (
                <>
                  <label>
                    账号
                    <input
                      name="account"
                      required
                      autoComplete="username"
                      placeholder="请输入账号"
                      maxLength={64}
                    />
                  </label>
                  <label>
                    密码
                    <input
                      name="password"
                      type="password"
                      required
                      autoComplete="current-password"
                      placeholder="请输入密码"
                      maxLength={128}
                    />
                  </label>
                </>
              )}
              {alert}
              <button className="primary" disabled={busy}>
                {busy ? "请稍候…" : person ? "保存并继续" : "登录"}
                <ArrowRightIcon />
              </button>
            </form>
            {person && logout}
          </section>
        </div>
      </main>
    );
  return (
    <main>
      <header>
        <div>
          <Brand />
          <span className="account">{state.person.account}</span>
          {logout}
        </div>
      </header>
      <section className="workspace">
        {alert}
        {selected ? (
          <>
            <button className="quiet" disabled={busy} onClick={() => refresh()}>
              <ArrowLeftIcon />
              返回项目列表
            </button>
            <h1>{selected.name}</h1>
            <span className="tag">{role(selected)}</span>
            <p>{selected.description}</p>
            <Guide
              key={"guide" + selected.id}
              changed={update}
              project={selected.name}
              pid={selected.id}
              owner={selected.role === "owner"}
              expired={expired}
            />
            {selected.role === "owner" && (
              <Members
                key={"members" + selected.id}
                pid={selected.id}
                expired={expired}
              />
            )}
            {selected.role === "owner" && (
              <SourceManagement
                key={"sources" + selected.id}
                pid={selected.id}
                expired={expired}
              />
            )}
            <RepositoryAccess key={"access" + selected.id} pid={selected.id} />
            <Timeline
              key={"timeline" + selected.id + "-" + revision}
              pid={selected.id}
            />
            <Knowledge
              key={"knowledge" + selected.id}
              pid={selected.id}
              owner={selected.role === "owner"}
            />
            <Published key={"published" + selected.id} pid={selected.id} />
            <Documents
              revision={revision}
              key={selected.id}
              pid={selected.id}
              owner={selected.role === "owner"}
              expired={expired}
            />
          </>
        ) : (
          <>
            <h1>我的项目</h1>
            <Research key={state.person.id} projects={state.projects} />
            {state.person.admin && (
              <Management sync={() => refresh()} me={state.person.id} />
            )}
            {state.projects.length ? (
              <>
                <p>选择一个项目，进入工作区。</p>
                <div className="cards">
                  {state.projects.map((p) => (
                    <button
                      key={p.id}
                      disabled={busy}
                      onClick={() => refresh(p.id)}
                    >
                      <div>
                        <ArchiveIcon width={22} height={22} />
                        <span className="tag">{role(p)}</span>
                      </div>
                      <strong>{p.name}</strong>
                      <p>{p.description}</p>
                      <small>
                        {p.status === "ready" ? "资料可用" : "暂无有效资料"}
                      </small>
                      <div>
                        进入工作区
                        <ArrowRightIcon />
                      </div>
                    </button>
                  ))}
                </div>
              </>
            ) : (
              <div className="empty">
                <ArchiveIcon />
                <p>当前没有可访问的项目，请联系项目负责人。</p>
              </div>
            )}
          </>
        )}
      </section>
    </main>
  );
}
