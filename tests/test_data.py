import os
import time
import uuid
from pathlib import Path

import pymysql
import pytest
import redis
import yaml
from local_data import settings

ROOT = Path(__file__).resolve().parents[1]


def test_config():
    dev = settings("development")
    test = settings("test")
    assert dev["mysql_port"] != test["mysql_port"]
    assert dev["redis_port"] != test["redis_port"]
    assert dev["database"] != test["database"]
    for env in ("", "prod", "production", "testing"):
        with pytest.raises(ValueError):
            settings(env)
    for name in ["development", "test"]:
        config = yaml.safe_load((ROOT / f"deploy/{name}.yaml").read_text())
        assert config["name"] == f"knowhub-{name}"
        for service in config["services"].values():
            assert all(p.startswith("127.0.0.1:") for p in service["ports"])


@pytest.mark.parametrize("group", ["a", "b"])
def test_real_services(group):
    if os.getenv("KNOWHUB_INTEGRATION") != "test":
        pytest.skip("Requires isolated local test containers")
    cfg = settings(os.environ["KNOWHUB_INTEGRATION"])
    db = pymysql.connect(
        host="127.0.0.1",
        port=cfg["mysql_port"],
        user="knowhub_test",
        password=os.environ["KH_TEST_MYSQL_PASSWORD"],
        database=cfg["database"],
        connect_timeout=8,
        read_timeout=30,
    )
    cache = redis.Redis(
        host="127.0.0.1",
        port=cfg["redis_port"],
        password=os.environ["KH_TEST_REDIS_PASSWORD"],
        db=1 if group == "a" else 2,
        socket_timeout=8,
        decode_responses=True,
    )
    table = "probe_" + uuid.uuid4().hex
    key = "probe:" + uuid.uuid4().hex
    with db, cache, db.cursor() as cur:
        cur.execute("SELECT DATABASE(), VERSION()")
        name, version = cur.fetchone()
        assert name == "knowhub_test" and version.startswith("8.4.")
        cur.execute(f"CREATE TABLE {table} (id INT PRIMARY KEY) ENGINE=InnoDB")
        try:
            cur.execute(f"INSERT INTO {table} VALUES (1)")
            db.rollback()
            cur.execute(f"SELECT COUNT(*) FROM {table}")
            assert cur.fetchone() == (0,)
            cur.execute(f"INSERT INTO {table} VALUES (2)")
            db.commit()
            cur.execute(f"SELECT id FROM {table}")
            assert cur.fetchone() == (2,)
            assert cache.set(key, group, ex=2, nx=True)
            assert cache.get(key) == group
            time.sleep(2.2)
            assert cache.get(key) is None
        finally:
            cur.execute(f"DROP TABLE IF EXISTS {table}")
            cache.delete(key)
