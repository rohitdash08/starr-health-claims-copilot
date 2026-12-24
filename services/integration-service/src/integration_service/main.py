from fastapi import FastAPI

from .config import Settings
from .routes import install


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()
    app = FastAPI(title=config.service_name)

    @app.get("/health/live")
    def live() -> dict[str, str]:
        return {"service": config.service_name, "status": "alive"}

    @app.get("/health/ready")
    def ready() -> dict[str, str]:
        return {"service": config.service_name, "status": "ready"}

    install(app)
    return app
