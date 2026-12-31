"""Worker drives a bidirectional channel. Runtime never chooses the callback URL."""

import json
import os
import time

import httpx
from app.api.models import decrypt
from app.db.models import ModelConfiguration
from app.internal import issue, runtime_host, seal, unseal
from app.jobs import events, tools
from app.jobs.failures import Failure
from app.protocol import Tool
from cryptography.exceptions import InvalidTag
from cryptography.fernet import InvalidToken


def preview(raw):
    from pydantic_core import from_json

    try:
        rows = from_json(raw, allow_partial="trailing-strings")
    except ValueError:
        return ""
    if not isinstance(rows, list):
        return ""
    return "\n".join(
        r["text"] for r in rows if isinstance(r, dict) and isinstance(r.get("text"), str)
    )


def callback(s, ctx, req):
    msg = Tool.model_validate(req)
    if (msg.run_id, msg.attempt_id) != (ctx["run_id"], ctx["attempt_id"]):
        raise Failure("service_auth")
    args = msg.args.model_dump(exclude={"name"})
    if msg.args.name == "read_document_sections":
        values = args["section_id"].split(":")
        if len(values) != 3 or not all(v.isdecimal() for v in values):
            raise ValueError("section")
        args = dict(zip(("version_id", "section", "position"), map(int, values), strict=True))
    return tools.read(s, ctx, msg.args.name, args)


def exchange(client, ctx, payload):
    path = "/internal/run"
    try:
        token = issue(ctx, path)
        body = seal(token, path, ctx, payload)
    except ValueError:
        raise Failure("service_auth") from None
    res = client.post(path, content=body)
    if res.status_code == 401:
        raise Failure("service_auth")
    res.raise_for_status()
    try:
        message = unseal(res.content, token, path)
        if "outcome" in message:
            raise Failure("service")
        return message
    except (ValueError, InvalidTag):
        raise Failure("service_auth") from None


class AnswerRefs:
    """A new table per model attempt. Never accept raw or approximate source IDs."""

    def __init__(self):
        self.ids = {}

    def expose(self, rows):
        output = []
        for row in rows:
            if "id" not in row:
                output.append(row)
                continue
            label = f"E{len(self.ids) + 1}"
            self.ids[label] = row["id"]
            output.append({**row, "id": label})
        return output

    def restore(self, raw):
        try:
            rows = json.loads(raw)
            for row in rows:
                if not isinstance(row["refs"], list):
                    return "[]"
                row["refs"] = [self.ids[key] for key in row["refs"]]
            return json.dumps(rows, ensure_ascii=False)
        except (KeyError, TypeError, ValueError):
            return "[]"


def generate(job, *args, **kwargs):
    try:
        return _generate(job, *args, **kwargs)
    except httpx.HTTPError as exc:
        abort(tools.scope(job))
        raise Failure("timeout" if isinstance(exc, httpx.TimeoutException) else "network") from None
    except Exception:
        abort(tools.scope(job))
        raise


def _generate(job, mid, system, data, part="main", offer=lambda rows: rows, source=None):
    from app.jobs.worker import sessions

    factory = sessions()
    ctx = tools.scope(job)
    with factory.begin() as s:
        tools.guard(s, ctx)
        if source:
            source.authorize(s, job)
        row = s.get(ModelConfiguration, mid)
        if not row or not row.verified:
            raise Failure("configuration")
        try:
            secret = decrypt(row)
        except (ValueError, InvalidToken):
            raise Failure("configuration") from None
        settings = {
            "provider": row.provider,
            "address": row.address,
            "model": row.model,
            "key": secret,
        }
        events.append(
            s,
            job.id,
            job.attempt_id,
            "status",
            "正在整理回答" if job.kind == "answer" else "正在整理导览",
        )
    aliases = AnswerRefs() if job.kind == "answer" and "evidence" in data else None
    if aliases:
        data = {**data, "evidence": aliases.expose(data["evidence"])}
    port = int(os.getenv("KH_RUNTIME_PORT") or 8787)
    with httpx.Client(
        base_url=f"http://{runtime_host()}:{port}", trust_env=False, timeout=5
    ) as client:

        def send(**payload):
            return exchange(client, ctx, dict(part=part, **payload))

        with factory.begin() as s:
            tools.guard(s, ctx)
            if source:
                source.authorize(s, job)
            started = send(
                op="start",
                source=bool(source),
                settings=settings,
                system=system,
                input=json.dumps(data, ensure_ascii=False),
            )
        if not started.get("ok"):
            raise Failure(started.get("error", "service"))
        answers = {}
        raw = shown = ""
        while True:
            with factory.begin() as s:
                tools.guard(s, ctx)
                if source:
                    source.authorize(s, job)
                    msg = send(op="poll", answers=answers, permit=True)
            if not source:
                msg = send(op="poll", answers=answers)
            answers = {}
            if msg.get("error"):
                raise Failure(msg["error"])
            with factory.begin() as s:
                tools.guard(s, ctx)
                text = ""
                if job.kind == "answer" and not source and msg["delta"]:
                    raw += msg["delta"]
                    draft = preview(raw)
                    if draft.startswith(shown):
                        text = draft[len(shown) :]
                        shown = draft
                for i in range(0, len(text), 8000):
                    events.append(s, job.id, job.attempt_id, "delta", text[i : i + 8000])
                for req in msg["requests"]:
                    if source:
                        source.calls += 1
                        if source.calls > 4:
                            raise Failure("tool_limit")
                    try:
                        if source and req["args"]["name"] not in (
                            "search_project_documents",
                            "read_document_sections",
                        ):
                            result = source.call(s, req)
                            result["rows"] = aliases.expose(result["rows"])
                            answers[req["request_id"]] = result
                            continue
                        rows = offer(callback(s, ctx, req))
                        answers[req["request_id"]] = aliases.expose(rows) if aliases else rows
                    except ValueError:
                        raise Failure("parse") from None
            if msg["done"]:
                return aliases.restore(msg["output"]) if aliases else msg["output"]
            if not answers:
                time.sleep(0.05 if source else 0.2)


def abort(ctx):
    try:
        port = int(os.getenv("KH_RUNTIME_PORT") or 8787)
        with httpx.Client(
            base_url=f"http://{runtime_host()}:{port}", trust_env=False, timeout=2
        ) as client:
            return bool(exchange(client, ctx, {"op": "abort"}).get("aborted"))
    except (Failure, ValueError, httpx.HTTPError):
        return False
