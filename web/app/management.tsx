import { useState } from "react";
import Accounts from "./accounts";
import Operations from "./operations";
import Projects from "./projects";
import Models from "./models";
const panels = {
  accounts: "账号管理",
  projects: "项目管理",
  operations: "运行与审计",
};
export default function Management({
  me,
  sync,
}: {
  me: number;
  sync: () => Promise<void>;
}) {
  const [panel, set] = useState(() => location.hash.split("/")[2] || "");
  return (
    <section className="management">
      <div className="toolbar">
        {Object.entries(panels).map(([key, label]) => (
          <button
            key={key}
            className="quiet"
            aria-pressed={panel === key}
            onClick={() => {
              const next = panel === key ? "" : key;
              set(next);
              history.replaceState(
                null,
                "",
                next ? "#/admin/" + next : location.pathname,
              );
            }}
          >
            {label}
          </button>
        ))}
      </div>
      {panel === "accounts" && <Accounts me={me} />}
      {panel === "projects" && <Projects sync={sync} />}
      {panel === "operations" && <Operations />}
      <Models />
    </section>
  );
}
