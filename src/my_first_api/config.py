from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    app_name: str = "My First API"
    debug: bool = False
    log_level: str = "INFO"
    database_url: str = "sqlite:///./test.db"

    llm_api_key: str = ""
    llm_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    llm_model: str = "qwen4-max"
    router_model: str = "qwen4-35b-a3b"
    # env_file
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )
 # JWT 签名密钥，必须通过环境变量提供，留空时登录接口会直接报错
    jwt_secret: str = ""
    jwt_expire_minutes: int = 120

@lru_cache
def get_settings() -> Config:
    return Config()
