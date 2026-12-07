from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All configuration comes from environment variables (or a local .env file)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # No default: the app must refuse to start without a database, not guess one.
    database_url: SecretStr

    # "fake" means no external calls, so forgetting to configure is the safe case.
    llm_provider: Literal["groq", "gemini", "ollama", "openrouter", "fake"] = "fake"
    
    # Local embedding model. Downloaded once, then reused offline from the cache folder.
    embed_model: str = "BAAI/bge-small-en-v1.5"
    embed_cache_dir: str = ".cache/fastembed"
    
    rerank_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    
    # Only the seed script needs this. No default: a password must be chosen on purpose.
    demo_password: SecretStr | None = None
    
    # JSON log lines (BRIEF section 13). Never logs a question, prompt, token or document.
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # Signing key for access tokens. Checked at startup and before every use. See auth/tokens.py.
    jwt_secret: SecretStr | None = None
    access_token_minutes: int = 60
    login_max_failures: int = 5
    login_window_seconds: int = 300
    
    llm_local_only: bool = False
    allow_training_providers: bool = False
    
    # Starting value for the confidence gate: the best reranker score must reach it to answer.
    # From eval_runs id 14 (commit c4ec696, dev split, in-sample). See docs/decisions/0005.
    gate_threshold: float = -2.757

    # POST /chat limits. Each question costs model calls, so one user gets a bounded rate.
    chat_max_requests_per_minute: int = 20
    max_question_chars: int = 1000
    

    # Approvals and housekeeping (BRIEF section 8). The lifetime of a request for approval, and
    # the background sweep that expires overdue ones and settles tool calls that never finished.
    approval_ttl_hours: float = Field(default=24, gt=0)
    sweep_interval_seconds: float = Field(default=60, gt=0)
    # A tool call stuck in EXECUTING for longer than this is marked UNCERTAIN (never re-run). The
    # floor keeps it from touching a call that is simply still running.
    recovery_min_age_seconds: float = Field(default=300, ge=30)
    background_sweeper: bool = True  # switch off to run the sweep from outside the app instead

    # Answer cache (BRIEF section 10). "eval_only" caches only evaluation runs.
    llm_cache: Literal["off", "answers", "eval_only"] = "answers"
    llm_cache_ttl_seconds: int = 86400
    

    # LLM providers (BRIEF section 10). Keys come from the environment, never from code.
    llm_fallbacks: str = ""  # comma-separated names tried after llm_provider, for example "ollama"
    groq_api_key: SecretStr | None = None
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "openai/gpt-oss-20b"
    groq_reasoning_effort: Literal["low", "medium", "high"] = "low"
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_model: str | None = None  # no default: use a name from `ollama list`

    # Timeouts and deadlines. External-chain values first, local-only values after.
    llm_connect_timeout_seconds: float = 5
    llm_read_timeout_seconds: float = 20
    llm_local_read_timeout_seconds: float = 60
    llm_call_deadline_seconds: float = 30
    llm_local_call_deadline_seconds: float = 90
    llm_max_wait_seconds: float = 20  # longest Retry-After we will sit through
    run_deadline_seconds: float = 60
    run_local_deadline_seconds: float = 180
    
    # Gemini free tier: an API fallback that needs no download. Its terms allow training and
    # human review of requests, so it is only used when allow_training_providers is true.
    gemini_api_key: SecretStr | None = None
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    gemini_model: str | None = None  # no default: model names change, pick one from the live list
    gemini_reasoning_effort: Literal["low", "medium", "high"] | None = None  # None: not sent