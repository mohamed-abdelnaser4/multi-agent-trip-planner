"""FastAPI app: sessions, SSE chat, static GUI."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from trip_planner.config import WEB_DIR, settings
from trip_planner.observability import configure_observability
from trip_planner.session import store
from trip_planner.workflow import run_turn


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    configure_observability()
    yield


app = FastAPI(title="Trip Planner", version="0.1.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.middleware("http")
async def no_cache_frontend(request: Request, call_next) -> Response:
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store"
    return response


_rate_buckets: dict[str, deque[float]] = defaultdict(deque)


class MessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=settings.max_message_chars)


class DevConfig(BaseModel):
    failure_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    latency_ms: int | None = Field(default=None, ge=0, le=5000)


def _rate_limited(request: Request) -> bool:
    host = request.client.host if request.client else "unknown"
    now = time.time()
    bucket = _rate_buckets[host]
    while bucket and now - bucket[0] > 60:
        bucket.popleft()
    if len(bucket) >= settings.rate_limit_per_minute:
        return True
    bucket.append(now)
    return False


@app.get("/api/health")
async def health() -> dict:
    return {
        "status": "ok",
        "mode": "offline" if settings.offline_mode else "azure-openai",
        "simulated_data": True,
    }


@app.post("/api/sessions")
async def create_session(request: Request) -> dict:
    if _rate_limited(request):
        raise HTTPException(status_code=429, detail="Too many requests.")
    session = store.create()
    return {"session_id": session.id}


@app.get("/api/sessions/{session_id}/state")
async def get_state(session_id: str) -> JSONResponse:
    session = store.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    return JSONResponse(session.state.model_dump(mode="json"))


@app.delete("/api/sessions/{session_id}")
async def delete_session(session_id: str) -> dict:
    store.delete(session_id)
    return {"deleted": True}


@app.post("/api/sessions/{session_id}/reset")
async def reset_session(session_id: str) -> dict:
    session = store.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    session.reset()
    return {"reset": True}


@app.post("/api/sessions/{session_id}/messages")
async def post_message(session_id: str, body: MessageRequest, request: Request):
    if _rate_limited(request):
        raise HTTPException(status_code=429, detail="Too many requests.")
    session = store.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    if session.lock.locked():
        raise HTTPException(status_code=409, detail="A turn is already running.")
    await session.lock.acquire()

    async def stream():
        try:
            async for chunk in run_turn(session, body.text):
                yield chunk
        finally:
            session.lock.release()

    return EventSourceResponse(stream(), ping=15000)


@app.get("/api/dev/config")
async def get_dev_config() -> dict:
    return {
        "failure_rate": settings.mock_failure_rate,
        "latency_ms": settings.mock_latency_ms,
        "offline_mode": settings.offline_mode,
        "max_total_turns": settings.max_total_turns,
        "max_usd_per_session": settings.max_usd_per_session,
    }


@app.post("/api/dev/config")
async def set_dev_config(body: DevConfig) -> dict:
    if body.failure_rate is not None:
        settings.mock_failure_rate = body.failure_rate
    if body.latency_ms is not None:
        settings.mock_latency_ms = body.latency_ms
    return await get_dev_config()


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(Path(WEB_DIR) / "index.html")
