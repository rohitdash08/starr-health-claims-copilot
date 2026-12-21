from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ADJUDICATION_")

    service_name: Literal["adjudication-service"] = "adjudication-service"
    port: int = Field(default=8005, ge=1, le=65535)
