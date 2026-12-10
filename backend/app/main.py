"""RELAY backend: FastAPI app, routers and the /ws/live WebSocket."""
import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.agents.coordination import Forbidden, InvalidTransition
from app.api import assistant, disasters, incidents, intake, lab, metrics, ops, plans, resources, signals, sim, system, world
from app.channels import voice
from app.core.config import get_settings
from app.core.security import RateLimiter, SecurityMiddleware
from app.sim.seed import seed
from app.ws.manager import bind_loop, hub


@asynccontextmanager
async def lifespan(_: FastAPI):
    bind_loop(asyncio.get_running_loop())
    settings = get_settings()
    if settings.weak_secrets:
        if settings.environment == "production":
            raise RuntimeError(f"refusing to start in production with default secrets: {', '.join(settings.weak_secrets)}")
        logging.getLogger("relay.security").warning("default secrets in use (%s); set them before deploying",
                                                    ", ".join(settings.weak_secrets))
    # Auto-seed on first start (no-op when data exists). On PostgreSQL, Alembic has already created the schema.
    if get_settings().auto_seed:
        await asyncio.to_thread(seed)
    task = asyncio.create_task(sim.clock_loop())
    yield
    task.cancel()


app = FastAPI(title="RELAY API", version="0.2.0", lifespan=lifespan,
              description="Resilient Emergency Logistics & Adaptive Yield: multi-agent disaster response coordination.")
intake_limiter = RateLimiter(get_settings().intake_rate_limit_per_minute)
app.add_middleware(SecurityMiddleware, limiter=intake_limiter)
app.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_list, allow_credentials=False,
                   allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
                   allow_headers=["Content-Type", "X-Role", "X-Actor", "X-Officer-Token"])
app.include_router(system.router)
app.include_router(world.router)
app.include_router(intake.router)
app.include_router(sim.router)
app.include_router(incidents.router)
app.include_router(resources.router)
app.include_router(plans.router)
app.include_router(signals.router)
app.include_router(assistant.router)
app.include_router(metrics.router)
app.include_router(disasters.router)
app.include_router(ops.router)
app.include_router(lab.router)


@app.exception_handler(Forbidden)
async def _forbidden(_: Request, e: Forbidden):
    return JSONResponse({"detail": str(e)}, status_code=403)


@app.exception_handler(InvalidTransition)
async def _invalid(_: Request, e: InvalidTransition):
    return JSONResponse({"detail": str(e)}, status_code=409)


voice.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/media", StaticFiles(directory=voice.MEDIA_DIR), name="media")


@app.websocket("/ws/live")
async def live(ws: WebSocket):
    await hub.connect(ws)
    try:
        while True:
            msg = await ws.receive_text()
            if msg == "ping":
                await ws.send_text('{"type":"pong"}')
    except WebSocketDisconnect:
        await hub.disconnect(ws)
