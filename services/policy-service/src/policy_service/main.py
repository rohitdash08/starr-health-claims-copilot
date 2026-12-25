from fastapi import FastAPI

from .config import Settings
from .search import router as search_router
from .wording import router


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()
    app = FastAPI(title=config.service_name)
    app.include_router(router)
    app.include_router(search_router)

    @app.get("/health/live")
    def live() -> dict[str, str]:
        return {"service": config.service_name, "status": "alive"}

    @app.get("/health/ready")
    def ready() -> dict[str, str]:
        return {"service": config.service_name, "status": "ready"}

    return app
