import os
import sys
from pathlib import Path

import pymysql
import redis
from local_data import settings


def probe(mode, folder):
    if os.environ.get("KNOWHUB_INTEGRATION") != "test" or mode not in ("before", "after"):
        raise ValueError("only for the local test instance")
    cfg = settings("test")
    token = Path(folder).name
    if not token.isalnum():
        raise ValueError("invalid identifier")
    table = "restart_" + token
    conn = pymysql.connect(
        host="127.0.0.1",
        port=cfg["mysql_port"],
        user="knowhub_test",
        password=os.environ["KH_TEST_MYSQL_PASSWORD"],
        database=cfg["database"],
        connect_timeout=10,
        read_timeout=30,
    )
    options = {
        "host": "127.0.0.1",
        "port": cfg["redis_port"],
        "password": os.environ["KH_TEST_REDIS_PASSWORD"],
        "socket_timeout": 10,
        "decode_responses": True,
    }
    with (
        conn,
        conn.cursor() as cur,
        redis.Redis(db=1, **options) as a,
        redis.Redis(db=2, **options) as b,
    ):
        cur.execute("SELECT DATABASE(), VERSION()")
        db, version = cur.fetchone()
        assert db == "knowhub_test" and version.startswith("8.4.")
        print(mode, db, version, a.info("server")["redis_version"], flush=True)
        if mode == "before":
            cur.execute(f"CREATE TABLE {table} (id INT PRIMARY KEY) ENGINE=InnoDB")
            cur.execute(f"INSERT INTO {table} VALUES (42)")
            conn.commit()
            assert a.set(table, "alpha", nx=True, ex=1800)
            assert b.get(table) is None
            assert b.set(table, "beta", nx=True, ex=1800)
        cur.execute(f"SELECT id FROM {table}")
        assert cur.fetchone() == (42,)
        assert a.get(table) == "alpha" and b.get(table) == "beta"
        if mode == "after":
            cur.execute(f"DROP TABLE {table}")
            a.delete(table)
            b.delete(table)


if __name__ == "__main__":
    probe(*sys.argv[1:])
