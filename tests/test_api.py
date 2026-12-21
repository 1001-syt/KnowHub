import httpx
import pytest
from app.main import create_app
from fastapi import HTTPException

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client():
    app = create_app()

    @app.get("/exception")
    def fail():
        raise RuntimeError("SERVICE_KEY=hidden")

    @app.get("/forbidden")
    def deny():
        raise HTTPException(403, "SERVICE_KEY=hidden")

    @app.get("/validate")
    def validate(count: int):
        return count

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as session:
        yield session


async def test_live(client):
    response = await client.get("/health/live")
    assert isinstance(response, httpx.Response)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize(
    ("path", "status", "code"),
    [
        ("/missing", 404, "not_found"),
        ("/exception", 500, "internal_error"),
        ("/forbidden", 403, "request_failed"),
        ("/validate?count=SERVICE_KEY", 422, "invalid_request"),
    ],
)
async def test_errors(client, path, status, code):
    response = await client.get(path)
    assert response.status_code == status
    assert response.json() == {"error": {"code": code}}
    assert all(word not in response.text for word in ["SERVICE_KEY", "hidden", "Traceback"])
