"""Local host ports only. No fallback to application connection strings."""

import os
from contextlib import contextmanager


def settings(environment: str) -> dict:
    if environment == "test":
        port = int(os.getenv("KH_TEST_MYSQL_PORT", "13316"))
        if port not in (13316, 13326, 13336):
            raise ValueError("unexpected test port")
        return {
            "mysql_port": port,
            "redis_port": 16399 if port == 13336 else 16389,
            "database": "knowhub_test",
        }
    if environment == "development":
        return {"mysql_port": 13306, "redis_port": 16379, "database": "knowhub_dev"}
    raise ValueError("Invalid local environment")


@contextmanager
def isolated_broker():
    """Clean up only keys created in the dedicated test broker during this run."""
    import redis

    if os.getenv("APP_ENV") != "test" or os.getenv("KNOWHUB_INTEGRATION") != "test":
        raise RuntimeError("explicit test environment required")
    with redis.Redis(
        host="127.0.0.1",
        port=settings("test")["redis_port"],
        db=3,
        password=os.environ["KH_TEST_REDIS_PASSWORD"],
        socket_timeout=5,
    ) as client:
        before = set(client.scan_iter())
        try:
            yield
        finally:
            created = set(client.scan_iter()) - before
            keys = [
                k
                for k in created
                if k.startswith(b"_kombu.binding")
                or k in {b"answers", b"documents", b"unacked", b"unacked_index"}
            ]
            if keys:
                client.delete(*keys)
