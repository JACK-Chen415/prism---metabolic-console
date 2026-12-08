"""
应用配置管理
使用 pydantic-settings 从环境变量加载配置
"""

from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic import AnyHttpUrl, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """应用全局配置"""
    
    model_config = SettingsConfigDict(
        env_file=(".env", Path(__file__).resolve().parents[2] / ".runtime" / ".env.agent.local"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        hide_input_in_errors=True,
    )
    
    # 应用基本信息
    app_name: str = "Prism Metabolic Console"
    app_version: str = "1.0.0"
    debug: bool = False
    enable_local_verification_codes: bool = False
    
    # 服务器配置
    host: str = "0.0.0.0"
    port: int = 8000
    
    # 数据库配置
    database_url: str = "postgresql+asyncpg://prism:prism123@localhost:5433/prism_metabolic"
    
    # JWT 认证配置
    jwt_secret_key: str = "your-super-secret-key-change-in-production"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 30
    jwt_refresh_token_expire_days: int = 7
    
    # Optional OpenAI-compatible backend for the local Agent.
    agent_api_key: Optional[SecretStr] = None
    agent_base_url: Optional[AnyHttpUrl] = Field(default=None, repr=False)
    agent_model: Optional[str] = None
    agent_vision_model: Optional[str] = None
    agent_chat_disable_thinking: bool = False

    # Legacy Volcengine ARK settings.
    ark_api_key: Optional[str] = None  # ARK API Key
    doubao_model: Optional[str] = None  # 主多模态模型 endpoint/model
    doubao_endpoint_id: Optional[str] = None  # Deprecated: use DOUBAO_MODEL
    doubao_timeout_seconds: float = 60.0
    doubao_connect_timeout_seconds: float = 10.0
    doubao_max_retries: int = 1
    doubao_chat_max_tokens: int = 420
    doubao_vision_max_tokens: int = 2000
    doubao_vision_fast_max_tokens: int = 900

    # AI 聊天上下文保护
    chat_history_limit: int = 6
    chat_history_message_max_chars: int = 600
    chat_prompt_max_chars: int = 3500
    chat_context_budget_tokens: int = 8000
    
    # 文件存储配置
    upload_dir: str = "./uploads"
    max_upload_size_mb: int = 10
    
    # CORS 配置
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://localhost:3000",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:3000",
        "http://localhost:3001",
        "http://localhost:3002",
        "http://localhost:3003",
        "http://localhost:3004",
        "http://localhost:3005",
        "http://127.0.0.1:3001",
        "http://127.0.0.1:3002",
        "http://127.0.0.1:3003",
        "http://127.0.0.1:3004",
        "http://127.0.0.1:3005",
        "https://prism-metabolic-console.vercel.app"
    ]

    @model_validator(mode="after")
    def require_complete_agent_config(self):
        configured = (
            bool(self.agent_api_key and self.agent_api_key.get_secret_value().strip()),
            self.agent_base_url is not None,
            bool(self.agent_model and self.agent_model.strip()),
        )
        if (any(configured) or self.agent_vision_model or self.agent_chat_disable_thinking) and not all(configured):
            raise ValueError("请同时配置 AGENT_API_KEY、AGENT_BASE_URL 和 AGENT_MODEL")
        return self

    @property
    def active_agent_api_key(self) -> Optional[str]:
        if self.agent_base_url is not None and self.agent_api_key is not None:
            return self.agent_api_key.get_secret_value()
        return self.ark_api_key

    @property
    def main_agent_model(self) -> str:
        if self.agent_base_url is not None and self.agent_model is not None:
            return self.agent_model
        return self.main_doubao_model

    @property
    def main_doubao_model(self) -> str:
        """Return the single multimodal Doubao model used by all AI calls."""
        model = self.doubao_model or self.doubao_endpoint_id
        if not model:
            raise RuntimeError("豆包主模型未配置，请设置 DOUBAO_MODEL 环境变量")
        return model


@lru_cache
def get_settings() -> Settings:
    """获取缓存的配置实例"""
    return Settings()


settings = get_settings()
