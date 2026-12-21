from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="IDENTITY_")

    service_name: Literal["identity-service"] = "identity-service"
    port: int = Field(default=8001, ge=1, le=65535)
