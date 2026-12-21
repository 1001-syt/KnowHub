from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_81_topology():
    spec = yaml.safe_load((ROOT / "deploy/production.yaml").read_text(encoding="utf-8"))
    services = spec["services"]
    assert set(services) == {"nginx", "web", "api", "worker", "pi-runtime", "mysql", "redis"}
    assert [k for k, v in services.items() if "ports" in v] == ["nginx"]
    for name, v in services.items():
        assert "healthcheck" in v and "network_mode" not in v and not v.get("privileged")
        assert "upgrade" not in str(v.get("command", ""))
        if name in ("web", "pi-runtime"):
            assert not any(x in str(v) for x in ("MYSQL", "KH_DB", "documents:", "MASTER_KEY"))
            assert "data" not in v["networks"]
        if name in ("api", "worker"):
            assert "documents:/documents" in v["volumes"]
            assert v["environment"]["APP_ENV"] == "production"
    assert services["api"]["image"] == services["worker"]["image"]
    assert "noeviction" in str(services["redis"])
    assert spec["networks"]["data"]["internal"]


def test_81_runtime(monkeypatch):
    from app.internal import runtime_host

    for env in ("test", "development", "production"):
        monkeypatch.setenv("APP_ENV", env)
        assert runtime_host() == ("pi-runtime" if env == "production" else "127.0.0.1")
