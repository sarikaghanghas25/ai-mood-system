from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Values can also come from backend/.env (git-ignored)
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parent.parent / ".env",
        extra="ignore",
    )

    APP_NAME: str = "AI Mood Detection & Personalized Recommendation System"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = True

    DATABASE_URL: str = "sqlite:///./mood_system.db"

    # Comma-separated websites allowed to call the API, e.g.
    # "https://my-mood.vercel.app". localhost always works for development.
    CORS_ORIGINS: str = ""

    JWT_SECRET_KEY: str = "change-this-secret-key"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    # AI Companion chatbot, tried in this order:
    # 1. Claude (paid) - only when a key is set
    ANTHROPIC_API_KEY: str = ""
    # 2. Gemini (free tier at aistudio.google.com) - only when a key is set.
    #    Free-tier messages may be used by Google to improve its products.
    GEMINI_API_KEY: str = ""
    # Model names change over time; pick a current free one in AI Studio
    GEMINI_MODEL: str = "gemini-2.5-flash"
    GEMINI_URL: str = "https://generativelanguage.googleapis.com"
    # Mood check-ins are read by Gemini too (needs the key), with the local
    # model as the backup. false keeps every check-in on this server.
    GEMINI_MOOD: bool = True
    GEMINI_MOOD_TIMEOUT: float = 8
    # Tried in this order. The small "lite" models answer in a second or two;
    # the chat model took about ten for one check-in
    GEMINI_MOOD_MODELS: str = "gemini-flash-lite-latest,gemini-3.5-flash-lite"
    # 3. Free local model through Ollama - empty OLLAMA_MODEL turns it off
    OLLAMA_URL: str = "http://127.0.0.1:11434"
    # gemma2:9b understood Hinglish far better than qwen2.5:7b in testing
    OLLAMA_MODEL: str = "gemma2:9b"
    # 4. Otherwise the built-in rule-based replies


settings = Settings()
