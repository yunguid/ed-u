"""FastAPI app: registers the routers in edu.api.*, the SSE event stream, lesson media and the built web UI.

Contracts other modules rely on:

1. Routes live in edu.api.{library, lessons, placements, practice, uploads, tutor}, each exposing `router`; every
   route takes the edu.api.User dependency. edu.store's NotFound -> 404 and Conflict -> 409.
2. GET /api/events is one SSE stream of unnamed events (read them with EventSource.onmessage): `data` is the
   JSON event, whose "type" is "job", "lesson", "placement" or "attempt" (shapes in edu.jobs and the architecture
   document), and `id` is the bus id. On reconnect the browser's Last-Event-ID header replays newer buffered
   events. Refetch /api/graph on every `open` event to cover anything the buffer no longer holds (e.g. after a
   server restart).
3. The Host header must be localhost or 127.0.0.1 (any port), else 400. An Origin header, when present, must
   equal http://<Host>, else 403. A dev proxy must therefore keep the browser's Host header (Vite's default;
   do not set changeOrigin).
4. /media/lessons/<path> serves .mp4, .vtt, .wav and .png files under data/lessons/ with Range support. Other
   files (answer keys, plans, uploads, the TTS cache, the database) are never served.
"""

from collections.abc import AsyncIterable, AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from starlette.datastructures import Headers
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from edu import config, store
from edu.api import Jobs, User, lessons, library, placements, practice, tutor, uploads
from edu.jobs import JobManager

ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
MEDIA_SUFFIXES = {".mp4", ".vtt", ".wav", ".png"}


async def stream_events(
    jobs: Jobs, user: User, last_event_id: Annotated[int | None, Header()] = None
) -> AsyncIterable[ServerSentEvent]:
    async for event_id, event in jobs.bus.subscribe(last_event_id):
        yield ServerSentEvent(data=event, id=str(event_id))


async def serve_media(path: str) -> FileResponse:
    file = (config.DATA_DIR / path).resolve()
    if file.suffix not in MEDIA_SUFFIXES or not file.is_relative_to(config.LESSONS_DIR.resolve()) or not file.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(file)


async def serve_spa(path: str) -> FileResponse:
    if path == "api" or path.startswith("api/"):
        raise HTTPException(404, "not found")
    dist = config.WEB_DIST.resolve()
    file = (dist / path).resolve()
    if path and file.is_relative_to(dist) and file.is_file():
        return FileResponse(file)
    if not (dist / "index.html").is_file():
        raise HTTPException(404, "the web UI is not built; run `npm run build` in web/")
    return FileResponse(dist / "index.html")


class SameOriginMiddleware:
    """Refuse (403) any request whose Origin header is not the app's own origin, http://<Host>."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            headers = Headers(scope=scope)
            origin = headers.get("origin")
            if origin is not None and origin != f"http://{headers.get('host')}":
                await JSONResponse({"detail": "cross-origin request refused"}, 403)(scope, receive, send)
                return
        await self.app(scope, receive, send)


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with JobManager() as jobs:
            app.state.jobs = jobs
            yield

    app = FastAPI(title="ed-u", lifespan=lifespan)
    app.add_middleware(SameOriginMiddleware)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)
    app.add_exception_handler(store.NotFound, _not_found)
    app.add_exception_handler(store.Conflict, _conflict)
    for module in (library, lessons, placements, practice, uploads, tutor):
        app.include_router(module.router)
    app.add_api_route("/api/events", stream_events, methods=["GET"], response_class=EventSourceResponse)
    app.add_api_route("/media/{path:path}", serve_media, methods=["GET"])
    app.add_api_route("/{path:path}", serve_spa, methods=["GET"], include_in_schema=False)
    return app


async def _not_found(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, 404)


async def _conflict(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, 409)
