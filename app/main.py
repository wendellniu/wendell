import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api import api_router, paper_router
from .settings import settings


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(instance: FastAPI):
        from .api import get_state

        app_state = get_state()
        if app_state.auto.status.enabled:
            app_state.background_task = app_state.auto.start_background_task(app_state)
        try:
            yield
        finally:
            if app_state.background_task:
                app_state.background_task.cancel()
                try:
                    await app_state.background_task
                except asyncio.CancelledError:
                    pass
            await app_state.client.close()

    app = FastAPI(title="Binance Futures LLM Trading", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
    app.include_router(api_router)
    app.include_router(paper_router, prefix="/paper/api/v1")
    return app


app = create_app()


@app.get("/health")
async def root_health() -> dict[str, str]:
    return {"status": "ok", "environment": settings.environment}
