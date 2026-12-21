from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="INTEGRATION_")

    service_name: Literal["integration-service"] = "integration-service"
    port: int = Field(default=8006, ge=1, le=65535)
