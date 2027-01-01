"""Fresh database, queue, document root, app processes and browser contexts."""

import os
import secrets
import subprocess
import sys

import pytest
from app.db.connection import database_url
from app.db.models import Base
from drill import blank
from sqlalchemy import create_engine, select
from test_recovery import temporary_redis


@pytest.fixture
def isolated_database(tmp_path, monkeypatch):
    import socket

    assert os.environ["APP_ENV"] == "test" and os.environ["KNOWHUB_INTEGRATION"] == "test"
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("KH_NGINX", raising=False)
    monkeypatch.setenv("KH_TEST_REDIS_PASSWORD", secrets.token_hex(24))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 16399 if os.getenv("KH_TEST_MYSQL_PORT") == "13336" else 16389))
    with blank(tmp_path, monkeypatch):
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
        subprocess.run([sys.executable, "-m", "alembic", "check"], check=True)
        subprocess.run([sys.executable, "-m", "alembic", "current"], check=True)
        yield
        engine = create_engine(database_url(True))
        with engine.connect() as c:
            for table in Base.metadata.sorted_tables:
                assert c.execute(select(table).limit(1)).first() is None
        engine.dispose()
        print("Clean after tests:", len(Base.metadata.tables), "empty tables")


@pytest.fixture
def isolated_stack(isolated_database, tmp_path):
    with temporary_redis(tmp_path) as client:
        assert not client.dbsize()
        yield
        assert not client.dbsize()
        print("Clean after tests: 0 Redis keys")


def test_92(isolated_stack, monkeypatch):
    monkeypatch.setenv("KH_WEB_TEST", "80 ")
    subprocess.run([sys.executable, "tests/phase2_web.py", "--documents"], check=True)


def test_93(isolated_stack, monkeypatch):
    """Replay the fixed V1 document, citation, revocation and onboarding scenarios."""
    cases = [
        "tests/test_phase4.py::test_40_pilot",
        "tests/test_phase4.py::test_41_replace",
        "tests/test_phase4.py::test_42_read",
        "tests/test_phase6.py::test_59_history",
        "tests/test_phase6.py::test_65_revoke",
        "tests/test_phase6.py::test_65_open_stream",
        "tests/test_delivery.py::test_92_delivery",
    ]
    subprocess.run([sys.executable, "-m", "pytest", "-v", "--tb=short", *cases], check=True)
    monkeypatch.setenv(
        "KH_WEB_TEST", "资料导入、版本、成员权限与安全阅读|74 历史|78 空状态|80 管理员"
    )
    subprocess.run([sys.executable, "tests/phase2_web.py", "--documents"], check=True)


def test_sources(isolated_stack, monkeypatch):
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-v",
            "--tb=short",
            "tests/test_source_fixtures.py",
            "tests/test_sources.py",
        ],
        check=True,
    )
    monkeypatch.setenv("KH_WEB_TEST", "9[5-7] ")
    subprocess.run([sys.executable, "tests/phase2_web.py", "--documents"], check=True)


def test_stages(isolated_stack):
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--tb=short",
            "tests/test_project_files.py",
            "tests/test_project_import.py",
        ],
        check=True,
    )


def test_imports(isolated_stack, monkeypatch):
    test_stages(isolated_stack)
    monkeypatch.setenv("KH_WEB_TEST", os.getenv("KH_IMPORT_WEB", r"(98|99|10[0-8]) "))
    subprocess.run([sys.executable, "tests/phase2_web.py", "--documents"], check=True)


def test_full(isolated_stack, monkeypatch):
    """The broker restart case must run separately with exclusive use of its port."""
    monkeypatch.delenv("KH_RECORD_RECALL", raising=False)
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests",
            "-q",
            "--tb=short",
            "--ignore=tests/test_recovery.py",
        ],
        check=True,
    )
    monkeypatch.setenv("KH_WEB_TEST", ".*")
    subprocess.run([sys.executable, "tests/phase2_web.py", "--documents"], check=True)


def test_interruption(isolated_database):
    subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_recovery.py", "-q", "--tb=short"], check=True
    )


def test_demo(isolated_stack):
    subprocess.run([sys.executable, "tests/phase2_web.py", "--documents", "--manual"], check=True)


def test_snapshots(isolated_stack, monkeypatch):
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-v",
            "--tb=short",
            "tests/test_snapshots.py",
            "tests/test_source_worker.py",
            "tests/test_candidate_tree.py",
            "tests/test_python_dependencies.py",
            "tests/test_node_dependencies.py",
            "tests/test_deployment_facts.py",
            "tests/test_gateway_routes.py",
            "tests/test_technology.py",
            "tests/test_project_import.py::test_107_once",
        ],
        check=True,
    )
    monkeypatch.setenv("KH_WEB_TEST", r"(107|111|116) ")
    subprocess.run([sys.executable, "tests/phase2_web.py", "--documents"], check=True)


def test_parsing(isolated_stack, monkeypatch):
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--tb=short",
            "tests/test_source_analysis.py",
            "tests/test_source_cache.py",
        ],
        check=True,
    )
    monkeypatch.setenv("KH_WEB_TEST", r"(116|125) ")
    subprocess.run([sys.executable, "tests/phase2_web.py", "--documents"], check=True)


def test_release(isolated_stack, monkeypatch):
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-s",
            "--tb=short",
            "tests/test_source_release.py",
            "-k",
            os.getenv("KH_RELEASE_FILTER") or "test_",
        ],
        check=True,
    )
    if not os.getenv("KH_RELEASE_FILTER") or os.getenv("KH_RELEASE_WEB"):
        monkeypatch.setenv("KH_WEB_TEST", os.getenv("KH_RELEASE_WEB") or r"(129|134) ")
        subprocess.run([sys.executable, "tests/phase2_web.py", "--documents"], check=True)


def test_sourceqa(isolated_stack, monkeypatch):
    if not os.getenv("KH_QA_WEB") or os.getenv("KH_QA_FILTER") not in ("test_143", "test_146"):
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "--tb=short",
                "tests/test_source_agent.py",
                "tests/test_source_guide.py",
                "-k",
                os.getenv("KH_QA_FILTER") or "test_",
            ],
            check=True,
        )
    if not os.getenv("KH_QA_FILTER") or os.getenv("KH_QA_WEB"):
        monkeypatch.setenv("KH_WEB_TEST", os.getenv("KH_QA_WEB") or r"(143|146) ")
        subprocess.run([sys.executable, "tests/phase2_web.py", "--documents"], check=True)


def test_development(isolated_stack, monkeypatch):
    subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_development.py", "-q", "--tb=short"],
        check=True,
    )

    if os.getenv("KH_DEVELOPMENT_WEB"):
        monkeypatch.setenv("KH_WEB_TEST", r"(149|161) ")
        subprocess.run([sys.executable, "tests/phase2_web.py", "--documents"], check=True)


def test_remote(isolated_stack, monkeypatch):
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/test_remote.py",
            "tests/test_provider.py",
            "tests/test_repository_privacy.py",
            "-q",
            "--tb=short",
        ],
        check=True,
    )
    if os.getenv("KH_REMOTE_WEB"):
        monkeypatch.setenv("KH_WEB_TEST", ".*" if os.getenv("KH_REMOTE_WEB") == "all" else "149 ")
        subprocess.run([sys.executable, "tests/phase2_web.py", "--documents"], check=True)


def test_live_repositories(isolated_stack):
    subprocess.run(
        [sys.executable, "-m", "pytest", "tests/live_repositories.py", "-s", "-v", "--tb=short"],
        check=True,
    )


def test_relations(isolated_stack, monkeypatch):
    subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_relations.py", "-q", "--tb=short"], check=True
    )
    if os.getenv("KH_RELATIONS_WEB"):
        monkeypatch.setenv("KH_WEB_TEST", r"(116|168) ")
        subprocess.run([sys.executable, "tests/phase2_web.py", "--documents"], check=True)


def test_study(isolated_stack):
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/source_study.py",
            "-s",
            "-q",
            "--tb=short",
            "-k",
            os.getenv("KH_STUDY", "173"),
        ],
        check=True,
    )


def test_reading(isolated_stack):
    """Source evidence, legacy references, revocation, isolation and both wire endpoints."""
    cases = [
        "tests/test_reading.py",
        "tests/test_protocol.py",
        "tests/test_self_sample.py",
        "tests/test_source_agent.py",
        "tests/test_source_release.py",
        "tests/test_source_guide.py",
        "tests/test_snapshots.py::test_113_evidence",
        "tests/test_snapshots.py::test_114_by_manifest",
        "tests/test_snapshots.py::test_115_deployment",
        "tests/test_delivery.py",
        "tests/source_study.py::test_178",
        "tests/test_source_analysis.py",
        "tests/test_relations.py",
    ]
    subprocess.run([sys.executable, "-m", "pytest", *cases, "-q", "--tb=short"], check=True)


def test_multilingual(isolated_stack):
    """Built alternate web bundle and pi runtime, isolated services and worker."""
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-s",
            "--tb=short",
            "tests/test_multilingual.py",
            "tests/test_multilingual_stack.py",
            "tests/test_source_cache.py",
            "tests/test_source_release.py",
            "tests/test_graph.py",
            "tests/test_relations.py",
            "tests/test_reading.py",
            "tests/test_source_agent.py::test_200_terms",
            "tests/test_source_analysis.py",
            "tests/test_project_files.py",
            "tests/test_protocol.py",
            "tests/test_delivery.py",
        ],
        check=True,
    )


def test_research_web(isolated_stack, monkeypatch):
    monkeypatch.setenv("KH_WEB_TEST", "231 ")
    subprocess.run([sys.executable, "tests/phase2_web.py", "--documents"], check=True)


def test_knowledge(isolated_stack, monkeypatch):
    cases = [
        "tests/test_knowledge.py",
        "tests/test_phase25.py",
        "tests/test_phase4.py::test_40_pilot",
        "tests/test_phase4.py::test_41_replace",
        "tests/test_phase4.py::test_42_read",
        "tests/test_phase6.py::test_59_history",
        "tests/test_phase6.py::test_65_revoke",
        "tests/test_phase6.py::test_65_open_stream",
        "tests/test_source_agent.py::test_140_evidence",
        "tests/test_source_agent.py::test_141_topic",
        "tests/test_source_agent.py::test_193_login",
        "tests/test_source_agent.py::test_201_injection",
        "tests/test_source_release.py::test_130_definitions",
        "tests/test_source_release.py::test_134_history",
        "tests/test_source_release.py::test_135_invalidation",
        "tests/source_study.py::test_178",
        "tests/test_reading.py",
        "tests/test_multilingual.py",
        "tests/test_delivery.py",
    ]
    subprocess.run([sys.executable, "-m", "pytest", "-v", "--tb=short", *cases], check=True)
    knowledge_browser(monkeypatch)


def knowledge_browser(monkeypatch):
    monkeypatch.setenv(
        "KH_WEB_TEST", "251 |231 |资料导入、版本、成员权限与安全阅读|74 历史|78 空状态|80 管理员"
    )
    subprocess.run([sys.executable, "tests/phase2_web.py", "--documents"], check=True)


def test_unified(isolated_stack, monkeypatch):
    cases = os.getenv("KH_UNIFIED_CASES", "tests/test_inquiry.py tests/test_phase26.py")
    if cases:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-v",
                "--capture=tee-sys",
                "--tb=short",
                *cases.split(),
            ],
            check=True,
        )
    if os.getenv("KH_WEB_TEST") != "off":
        monkeypatch.setenv("KH_WEB_TEST", os.getenv("KH_WEB_TEST", "252 "))
        subprocess.run([sys.executable, "tests/phase2_web.py", "--documents"], check=True)
