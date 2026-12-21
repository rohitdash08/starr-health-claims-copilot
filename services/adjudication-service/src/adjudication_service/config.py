from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ADJUDICATION_")

    service_name: Literal["adjudication-service"] = "adjudication-service"
    host: str = Field(default="127.0.0.1", pattern=r"^\S+$")
    environment: Literal["local", "test", "development", "staging", "production"] = (
        "local"
    )
    port: int = Field(default=8005, ge=1, le=65535)
