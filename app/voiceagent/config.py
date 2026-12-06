"""Settings, read from environment variables (see .env.example)."""
from __future__ import annotations

import os
from dataclasses import dataclass


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass(frozen=True)
class Config:
    database_url: str = _env("DATABASE_URL", "postgresql://app_user:app@localhost:5432/voiceagent")
    ollama_url: str = _env("OLLAMA_URL", "http://localhost:11434/v1")
    ollama_model: str = _env("OLLAMA_MODEL", "qwen3:4b-instruct")
    # How the AI writes. Defaults follow Qwen's advice for qwen3 instruct models; the
    # presence penalty and the length cap stop small models from repeating one sentence
    # forever. LLM_MAX_TOKENS ~150 is two or three spoken Tamil sentences.
    llm_temperature: float = float(_env("LLM_TEMPERATURE", "0.7"))
    llm_top_p: float = float(_env("LLM_TOP_P", "0.8"))
    llm_presence_penalty: float = float(_env("LLM_PRESENCE_PENALTY", "1.5"))
    llm_max_tokens: int = int(_env("LLM_MAX_TOKENS", "150"))
    whisper_model: str = _env("WHISPER_MODEL", "small")
    tts_url: str = _env("TTS_URL", "http://localhost:5000/synthesize")
    max_call_seconds: int = int(_env("MAX_CALL_SECONDS", "600"))
    # Seconds of caller silence before the AI replies.
    turn_end_silence: float = float(_env("TURN_END_SILENCE", "0.8"))
    timezone: str = _env("TIMEZONE", "Asia/Kolkata")
    log_level: str = _env("LOG_LEVEL", "INFO")

    # Phone company (SIP trunk). Calls arriving on the trunk for a number that is not in the
    # phone_numbers table are treated as calls to this number (providers often send their
    # account name instead of the dialled number).
    trunk_default_number: str = _env("TRUNK_DEFAULT_NUMBER")
    trunk_dial_format: str = _env("TRUNK_DIAL_FORMAT", "0")
    outbound_caller_id: str = _env("OUTBOUND_CALLER_ID") or _env("TRUNK_DEFAULT_NUMBER")

    # Asterisk REST interface, used to start outbound calls.
    ari_url: str = _env("ARI_URL", "http://127.0.0.1:8088/ari")
    ari_user: str = _env("ARI_USER", "voiceagent")
    ari_password: str = _env("ARI_PASSWORD")
    ring_seconds: int = int(_env("RING_SECONDS", "30"))

    # Email alerts for new messages and bookings (any mail service: Gmail, Zoho, your host...).
    # Empty SMTP_HOST = no email alerts (webhook alerts still work).
    smtp_host: str = _env("SMTP_HOST")
    smtp_port: int = int(_env("SMTP_PORT", "587"))
    smtp_user: str = _env("SMTP_USER")
    smtp_password: str = _env("SMTP_PASSWORD")
    smtp_from: str = _env("SMTP_FROM") or _env("SMTP_USER")
    smtp_security: str = _env("SMTP_SECURITY", "starttls")   # starttls, ssl or none (tests only)
    # Used for links in alerts (https://<domain>/calls/...).
    dashboard_domain: str = _env("DASHBOARD_DOMAIN")
    # The call app, as the dashboard reaches it ("Test in browser" talks to it like Asterisk does).
    app_url: str = _env("APP_URL", "http://127.0.0.1:7860")


config = Config()
