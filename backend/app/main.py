import asyncio
import inspect
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import jobs, scheduler
from app.api import chat, events, health, products, shops
from app.api import jobs as jobs_api
from app.config import settings
from app.db import init_db
from app.events import bus
from app.features import include_routers, load_features, startup_hooks

log = logging.getLogger(__name__)


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    # httpx logs full request URLs at INFO, and Telegram URLs contain the bot token.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    bus.bind_loop(asyncio.get_running_loop())
    tasks: list[asyncio.Task] = []
    if settings.ENABLE_BACKGROUND:
        jobs.reset_running()
        tasks.append(asyncio.create_task(jobs.run_forever()))
        scheduler.start()
        for fn in startup_hooks():
            if inspect.iscoroutinefunction(fn):
                tasks.append(asyncio.create_task(fn()))
            else:
                fn()
    try:
        yield
    finally:
        scheduler.shutdown()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        bus.bind_loop(None)


def create_app() -> FastAPI:
    configure_logging()
    load_features()
    app = FastAPI(title="StockSense Agent", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    for module in (health, shops, products, events, chat, jobs_api):
        app.include_router(module.router)
    include_routers(app)
    return app


app = create_app()
