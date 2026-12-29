"""Search only validated static facts. Keep the original version and physical lines."""


def declarations(facts):
    rows = [f for f in facts if f["kind"] == "declared" and f["ecosystem"] in ("python", "node")]
    places = {(f["group"], f["line"]) for f in rows}
    for f in rows:
        group, line = f["group"], f["line"]
        start = end = line
        while start > line - 2 and (group, start - 1) in places:
            start -= 1
        while end < line + 1 and (group, end + 1) in places:
            end += 1
        name = f["name"]
        framework = name.lower() in {"fastapi", "django", "flask", "starlette", "sanic"}
        label = "后端框架" if framework else ""
        if f["ecosystem"] == "node":
            label = (
                "前端框架"
                if name.lower() in {"next", "react", "vue", "nuxt", "@angular/core", "svelte"}
                else ""
            )
            while end - start < 3 and (group, end + 1) in places:
                end += 1
        yield {
            "kind": "dependency",
            "region": {"first": start, "last": end},
            "name": name,
            "owner": group,
            "notes": label,
            "body": f"{name} {f['version']} {group}",
        }
