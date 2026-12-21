import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from sqlalchemy import URL
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine


def database_url(sync=False):
    env = os.environ["APP_ENV"]
    if env == "test":
        host, port, name, password = (
            "127.0.0.1",
            int(os.getenv("KH_TEST_MYSQL_PORT", "13316")),
            "knowhub_test",
            os.environ["KH_TEST_MYSQL_PASSWORD"],
        )
        if port not in (13316, 13326, 13336):
            raise ValueError("unexpected test port")
    elif env == "development":
        host, port, name, password = (
            "127.0.0.1",
            13306,
            "knowhub_dev",
            os.environ["KH_DEV_MYSQL_PASSWORD"],
        )
    elif env == "production":
        host, port, name, password = (
            os.environ["KH_DB_HOST"],
            3306,
            os.environ["KH_DB_NAME"],
            os.environ["KH_DB_PASSWORD"],
        )
    else:
        raise ValueError("unknown environment")
    return URL.create(
        "mysql+pymysql" if sync else "mysql+asyncmy",
        username=name,
        password=password,
        host=host,
        port=port,
        database=name,
        query={"charset": "utf8mb4"},
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    engine = create_async_engine(
        database_url(), pool_pre_ping=True, hide_parameters=True, isolation_level="READ COMMITTED"
    )
    app.state.engine = engine
    try:
        yield
    finally:
        await engine.dispose()


async def db(request: Request):
    async with AsyncSession(request.app.state.engine, expire_on_commit=False) as session:
        yield session
