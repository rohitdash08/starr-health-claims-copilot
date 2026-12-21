from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DOCUMENT_")

    service_name: Literal["document-service"] = "document-service"
    port: int = Field(default=8003, ge=1, le=65535)
