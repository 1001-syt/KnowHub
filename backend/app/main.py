from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException

from app.api import (
    admin,
    auth,
    code,
    conversations,
    documents,
    feedback,
    guides,
    jobs,
    knowledge,
    models,
    project_import,
    projects,
    repositories,
    research,
    sources,
)
from app.api.protection import protect
from app.db.connection import lifespan


class Liveness(BaseModel):
    status: str = "ok"


def error(status: int, code: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code}})


def create_app() -> FastAPI:
    api = FastAPI(
        dependencies=[Depends(protect)],
        lifespan=lifespan,
        debug=False,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    api.include_router(auth.router)
    api.include_router(feedback.router)
    api.include_router(code.router)
    api.include_router(knowledge.router)
    api.include_router(conversations.router)
    api.include_router(projects.router)
    api.include_router(sources.router)
    api.include_router(repositories.router)
    api.include_router(research.router)
    api.include_router(project_import.router)
    api.include_router(admin.router)
    api.include_router(models.router)
    api.include_router(guides.router)
    api.include_router(jobs.router)
    api.include_router(documents.router)

    @api.middleware("http")
    async def private(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @api.get("/health/live")
    def live() -> Liveness:
        return Liveness()

    @api.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException):
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "request_failed")
        return error(exc.status_code, code)

    @api.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError):
        return error(422, "invalid_request")

    @api.exception_handler(Exception)
    async def unexpected(_: Request, exc: Exception):
        return error(500, "internal_error")

    return api


app = create_app()
