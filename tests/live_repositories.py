"""Opt-in public read-only acceptance, separate from all offline regressions."""

import asyncio
import time
from urllib.parse import quote

import httpx
import pytest
import test_sources as sources
from app.db.models import Repository
from app.jobs.outbox import deliver
from app.jobs.repository_schedule import dispatch
from app.knowledge.snapshots import manifest
from app.knowledge.source_versions import read_version
from app.repositories import APIS
from test_phase3 import consumer, wait_for

api = sources.api
sessions = sources.sessions
anyio_backend = sources.anyio_backend
pytestmark = sources.pytestmark


def compare(client, kind, repo, preview):
    sha = preview["sha"]
    assert len(sha) == 40
    if kind == "github":
        root = APIS[kind] + "/repos/" + repo
        entries = client.get(root + "/contents", params={"ref": sha}).raise_for_status().json()
        sample = "README"
        data = (
            client.get(
                root + "/contents/" + sample,
                params={"ref": sha},
                headers={"Accept": "application/vnd.github.raw+json"},
            )
            .raise_for_status()
            .content
        )
    else:
        root = APIS[kind] + "/projects/" + quote(repo, safe="") + "/repository"
        entries = (
            client.get(root + "/tree", params={"ref": sha, "recursive": "true", "per_page": 100})
            .raise_for_status()
            .json()
        )
        assert len(entries) < 100
        sample = "README.md"
        data = (
            client.get(root + "/files/" + sample + "/raw", params={"ref": sha})
            .raise_for_status()
            .content
        )
    assert {i["path"] for i in preview["items"]} == {
        i["path"] for i in entries if i["type"] not in ("tree", "dir")
    }
    return sample, data


@pytest.mark.parametrize(
    "kind,repo,other",
    [
        ("github", "octocat/Hello-World", "octocat-patch-1"),
        ("gitlab", "gitlab-org/gitlab-test", "add-ipython-files"),
    ],
)
async def test_156(api, sessions, clean_queue, monkeypatch, kind, repo, other):
    from app.jobs.worker import app, publish

    monkeypatch.setenv("KH_REPOSITORY_APIS", APIS[kind])
    sid = await sources.create(api, kind=kind)
    url = f"sources/{sid}/repository"
    previous = None
    with (
        consumer("documents", "app.jobs.worker:app") as worker,
        httpx.Client(trust_env=False, timeout=20) as client,
    ):
        for branch in ("", other):
            body = {"address": APIS[kind], "repository": repo, "branch": branch}
            response = await api("PUT", url, json=body)
            assert response.is_success, response.text
            assert not response.json()["credential"]
            assert (await api("POST", url + "/sync")).status_code == 202
            with sessions.begin() as s:
                dispatch(
                    s, lambda key: app.send_task("knowhub.fetch", args=[key], queue="documents")
                )
            deadline = time.monotonic() + 150
            while True:
                with sessions() as s:
                    status = s.get(Repository, sid).status
                if status not in ("sent", "fetching"):
                    break
                assert time.monotonic() < deadline and worker.poll() is None
                await asyncio.sleep(0.5)
            assert status == "preview", status
            preview = (await api("GET", url)).json()["preview"]
            path, data = compare(client, kind, repo, preview)
            assert data != previous
            previous = data
            result = await api(
                "POST",
                url + "/confirm",
                json={"id": preview["id"], "token": preview["token"], "mirror": True},
            )
            assert result.is_success, result.text
            jid = result.json()["task_id"]
            with sessions.begin() as s:
                assert deliver(s, lambda key, k: publish(app, key, k), {"source"}) == jid
            wait_for(sessions, worker, jid, "succeeded", timeout=90)
            with sessions() as s:
                files = manifest(s, jid)
                assert read_version(files[path]) == data
                assert set(files) == {i["path"] for i in preview["items"] if not i["reason"]}
            assert (await api("GET", "code")).json()[0]["snapshot_id"] == jid
            print(
                kind,
                preview["sha"][:12],
                "listed",
                len(preview["items"]),
                "published",
                len(files),
                flush=True,
            )
        assert (await api("DELETE", url)).is_success
        assert (await api("POST", url + "/sync")).status_code == 409
        assert (await api("GET", "code")).json() == []
        with sessions.begin() as s:
            dispatch(s, lambda key: pytest.fail("scheduled after disconnect"))
