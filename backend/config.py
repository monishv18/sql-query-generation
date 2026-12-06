"""Application configuration loaded from environment / .env."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "hf.co/ay2r/sqlforge-3b:Q4_K_M"
    embedding_model: str = "all-MiniLM-L6-v2"
    chroma_persist_dir: str = str(ROOT_DIR / "data" / "chroma")
    schema_dir: str = str(ROOT_DIR / "data" / "schemas")
    examples_dir: str = str(ROOT_DIR / "data" / "examples")
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    temperature: float = 0.1
    max_tokens: int = 1024
    top_k_retrieval: int = 4

    # MySQL (Workbench / local server)
    mysql_host: str = "127.0.0.1"
    mysql_port: int = 3306
    mysql_user: str = "root"
    mysql_password: str = ""
    mysql_database: str = ""  # optional default schema; empty = all user DBs
    mysql_sync_on_startup: bool = True
    mysql_query_row_limit: int = 100
    default_sql_dialect: str = "mysql"


@lru_cache
def get_settings() -> Settings:
    return Settings()
