import logging
from contextlib import asynccontextmanager
from .db import engine
from .worker import Worker
from .jobs import router as jobs_router
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .trends.routes import router as trends_router
from .semantic.routes import router as semantic_router
from .api import router
from .ai.routes import router as ai_router
from .media import router as media_router
from .permissions import router as permissions_router
from .content import router as content_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("socialscope")


@asynccontextmanager
async def lifespan(app):
    worker = Worker(app.state.engine)
    worker.start()
    try:
        yield
    finally:
        worker.close()


app = FastAPI(title="SocialScope", version="0.12.0", lifespan=lifespan)
app.state.engine = engine
app.include_router(trends_router)
app.include_router(semantic_router)
app.include_router(ai_router)
app.include_router(jobs_router)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
app.include_router(router)
app.include_router(content_router)
app.include_router(media_router)
app.include_router(permissions_router)


def error(request, status, message):
    return JSONResponse({"message": message, "request_id": request.state.trace}, status_code=status)


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    response = error(request, exc.status_code, exc.detail)
    response.headers.update(exc.headers or {})
    return response


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return error(request, 422, "请检查必填项、字段长度和格式")


@app.exception_handler(IntegrityError)
async def conflict(request, exc):
    return error(request, 409, "平台账号已登记或关联对象已变更")


@app.middleware("http")
async def trace(request, call_next):
    start = perf_counter()
    request.state.trace = uuid4().hex
    try:
        response = await call_next(request)
    except Exception as exc:
        log.error("%s %s", request.state.trace, type(exc).__name__)
        response = error(request, 500, "服务异常，请检查本地日志")
    response.headers["X-Request-ID"] = request.state.trace
    log.info("%s %s %s %d %.1fms", request.state.trace, request.method,
             getattr(request.scope.get("route"), "path", "-"), response.status_code,
             (perf_counter() - start) * 1000)
    return response





