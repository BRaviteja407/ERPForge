"""
Centralised configuration for ERPForge.

Reads from environment variables and the .env file (when present).
Every other module pulls settings from this single source.

Mock mode has been removed — ERPForge always connects to a real
SQL Server database. DB_SERVER and DB_DATABASE are required.
"""

from pathlib import Path
from typing import Optional

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_DIR = Path(__file__).resolve().parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ----- LLM (Ollama — local, no API key) -----
    llm_provider: str = Field(default="ollama", alias="LLM_PROVIDER")
    llm_temperature: float = Field(default=0.1, alias="LLM_TEMPERATURE")
    llm_max_retries: int = Field(default=3, alias="LLM_MAX_RETRIES")

    # Ollama runs locally — no API key.
    #
    # MEASURED on the target box (32 GB RAM, NO GPU, 4 cores @ 2.1 GHz), warm,
    # model already resident:
    #     qwen2.5-coder:3b   2.85 tokens/sec
    #     qwen2.5-coder:7b   1.42 tokens/sec   (exactly 2x slower)
    #
    # The binding constraint is CPU throughput, not RAM — 32 GB would hold a 14b
    # model comfortably, but it would run at roughly 0.7 tok/s and a single view
    # generation would take over an hour. 3b is therefore the recommended default
    # on CPU-only hardware, not because it is the best model but because it is the
    # only size that completes in demo-tolerable time. Move to 7b or larger only
    # on a machine with a GPU.
    ollama_model: str = Field(default="qwen2.5-coder:3b", alias="OLLAMA_MODEL")
    ollama_base_url: str = Field(default="http://localhost:11434", alias="OLLAMA_BASE_URL")
    ollama_num_ctx: int = Field(default=8192, alias="OLLAMA_NUM_CTX")
    # Client-side timeouts, passed through ChatOllama(client_kwargs=...) to httpx.
    #
    # The read timeout means two different things depending on the call style:
    #   * STREAMING (SQL generation) — the gap allowed BETWEEN chunks. A slow but
    #     still-progressing generation is safe; a dropped stream fails fast.
    #   * NON-STREAMING (enrichment, which must parse a complete JSON array) —
    #     the budget for the WHOLE response.
    #
    # The non-streaming case sets the floor. Measured on the 4-core CPU-only
    # target box, one ~18-column enrichment batch on qwen2.5-coder:3b exceeded
    # 180s, so a short read timeout silently kills real enrichment calls. 300s
    # covers a batch on the larger 7b model with headroom. Connection drops are
    # still caught quickly by the connect timeout and utils/llm_retry.py.
    ollama_connect_timeout_seconds: float = Field(
        default=10.0, alias="OLLAMA_CONNECT_TIMEOUT_SECONDS"
    )
    ollama_read_timeout_seconds: float = Field(
        default=300.0, alias="OLLAMA_READ_TIMEOUT_SECONDS"
    )

    # ----- Retrieval (hybrid RAG + re-ranker) -----
    # bge-small-en-v1.5 (~130 MB) + bge-reranker-base run on CPU within 4 GB.
    embedding_model: str = Field(default="BAAI/bge-small-en-v1.5", alias="EMBEDDING_MODEL")
    reranker_model: str = Field(default="BAAI/bge-reranker-base", alias="RERANKER_MODEL")
    retrieval_use_dense: bool = Field(default=True, alias="RETRIEVAL_USE_DENSE")
    retrieval_use_reranker: bool = Field(default=True, alias="RETRIEVAL_USE_RERANKER")
    # STRICT: when True (default), the pipeline refuses to silently fall back to
    # weaker retrieval. If dense/rerank cannot load, it raises a clear error so
    # results are never misrepresented. Set to false only for a deliberate
    # bm25-only run.
    retrieval_strict: bool = Field(default=True, alias="RETRIEVAL_STRICT")

    # ----- Database (required) -----
    # ERPForge only ever runs against a live D365 SQL Server. There is no mock,
    # synthetic, or offline schema path — DB_SERVER and DB_DATABASE are mandatory.
    db_driver: str = Field(default="ODBC Driver 18 for SQL Server", alias="DB_DRIVER")
    db_server: str = Field(alias="DB_SERVER")
    db_database: str = Field(alias="DB_DATABASE")
    db_user: str = Field(default="", alias="DB_USER")
    db_password: str = Field(default="", alias="DB_PASSWORD")
    db_trust_server_cert: str = Field(default="yes", alias="DB_TRUST_SERVER_CERT")
    db_encrypt: str = Field(default="yes", alias="DB_ENCRYPT")

    # ----- Paths -----
    output_dir: str = Field(default="output", alias="OUTPUT_DIR")
    schema_cache_dir: str = Field(default="schema_cache", alias="SCHEMA_CACHE_DIR")
    logs_dir: str = Field(default="logs", alias="LOGS_DIR")
    docs_dir: str = Field(default="docs", alias="DOCS_DIR")

    # ----- Web search -----
    web_search_enabled: bool = Field(default=False, alias="WEB_SEARCH_ENABLED")
    # Table name prefix/suffix config for cloud-staged D365 environments
    table_prefix: str = Field(default="", alias="TABLE_PREFIX")
    table_suffix: str = Field(default="", alias="TABLE_SUFFIX")
    table_separator: str = Field(default="_", alias="TABLE_SEPARATOR")
    web_search_max_results: int = Field(default=5, alias="WEB_SEARCH_MAX_RESULTS")
    web_search_timeout_seconds: int = Field(default=10, alias="WEB_SEARCH_TIMEOUT_SECONDS")

    # ----- Validator -----
    logical_reads_warn_threshold: int = Field(default=10000, alias="LOGICAL_READS_WARN_THRESHOLD")
    validator_noexec_timeout_seconds: int = Field(default=30, alias="VALIDATOR_NOEXEC_TIMEOUT_SECONDS")

    # ----- Server -----
    host: str = Field(default="0.0.0.0", alias="HOST")
    port: int = Field(default=8000, alias="PORT")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    # ----- Derived helpers -----
    @property
    def odbc_connection_string(self) -> str:
        """Build a pyodbc connection string from current settings."""
        # Fail fast if placeholder values are still in use
        placeholders = {
            'your-sql-server-hostname-or-ip',
            'your-d365-database-name',
            'your-sql-login',
            'your-password',
        }
        if not self.db_server:
            raise ValueError(
                "DB_SERVER is required. "
                "Please set it to your SQL Server hostname or IP in backend/.env"
            )
        if self.db_server.lower() in placeholders:
            raise ValueError(
                f"DB_SERVER is still a placeholder: '{self.db_server}'\n"
                "Please set it to your actual SQL Server hostname or IP in backend/.env"
            )
        if not self.db_database:
            raise ValueError(
                "DB_DATABASE is required. "
                "Please set it to your D365 database name in backend/.env"
            )
        if self.db_database.lower() in placeholders:
            raise ValueError(
                f"DB_DATABASE is still a placeholder: '{self.db_database}'\n"
                "Please set it to your actual D365 database name in backend/.env"
            )
        if self.db_user and self.db_user.lower() in placeholders:
            raise ValueError(
                f"DB_USER is still a placeholder: '{self.db_user}'\n"
                "Please set it to your actual SQL login in backend/.env"
            )
        if self.db_password and self.db_password.lower() in placeholders:
            raise ValueError(
                f"DB_PASSWORD is still a placeholder.\n"
                "Please set it to your actual password in backend/.env"
            )

        parts = [
            f"DRIVER={{{self.db_driver}}}",
            f"SERVER={self.db_server}",
            f"DATABASE={self.db_database}",
            f"TrustServerCertificate={self.db_trust_server_cert}",
            f"Encrypt={self.db_encrypt}",
        ]
        if self.db_user:
            parts.append(f"UID={self.db_user}")
            parts.append(f"PWD={self.db_password}")
        else:
            parts.append("Trusted_Connection=yes")
        return ";".join(parts)

    @property
    def output_path(self) -> Path:
        return (BACKEND_DIR / self.output_dir).resolve()

    @property
    def schema_cache_path(self) -> Path:
        return (BACKEND_DIR / self.schema_cache_dir).resolve()

    @property
    def logs_path(self) -> Path:
        return (BACKEND_DIR / self.logs_dir).resolve()

    @property
    def docs_path(self) -> Path:
        return (BACKEND_DIR / self.docs_dir).resolve()

    def ensure_dirs(self) -> None:
        """Create runtime directories if they do not exist yet."""
        for path in (self.output_path, self.schema_cache_path, self.logs_path, self.docs_path):
            path.mkdir(parents=True, exist_ok=True)


# Module-level singleton — import this everywhere.
settings = Settings()
settings.ensure_dirs()
