"""음성 변환 프로바이더 라우터 및 하위 호환 파사드(GeminiTranscriber)."""

from __future__ import annotations

import requests  # 테스트 mock.patch("src.transcriber.requests.post") 하위 호환 유지

from src.config import AppConfig
from src.oauth import OAuthManager
from src.providers.api_key_provider import ApiKeyProvider
from src.providers.base import (
    BASE_URL,
    FILES_UPLOAD_URL,
    HOURLY_COST_USD,
    INLINE_LIMIT_BYTES,
    INTERACTIONS_URL,
    MODEL_ID,
    GeminiAPIError,
    ProviderError,
    TranscriptionResult,
    build_transcription_config,
    classify_error,
    estimate_cost_krw,
    extract_interaction_text,
    format_friendly_error,
    get_language_codes,
)
from src.providers.oauth_provider import OAuthProvider, build_auth_headers
from src.providers.paid_pass_provider import PaidPassProvider


class GeminiTranscriber:
    """하위 호환용 OAuth 2.0 Bearer 기반 gemini-transcribe-1 클라이언트."""

    def __init__(self, oauth: OAuthManager) -> None:
        self.oauth = oauth
        self._provider = OAuthProvider(oauth, http_client=requests)

    def transcribe_wav(self, wav_bytes: bytes, config: AppConfig) -> str:
        self._provider._http = requests
        return self._provider.transcribe_wav(wav_bytes, config).text

    @staticmethod
    def test_connection(oauth: OAuthManager, quota_project_id: str = "") -> tuple[bool, str]:
        return OAuthProvider.test_connection(oauth, quota_project_id, http_client=requests)


class ProviderRouter:
    """auth_mode('api_key' | 'oauth' | 'paid_pass')에 따라 프로바이더를 선택한다."""

    def __init__(self, oauth: OAuthManager) -> None:
        self.oauth = oauth
        self.api_key_provider = ApiKeyProvider()
        self.oauth_provider = OAuthProvider(oauth)
        self.paid_pass_provider = PaidPassProvider()

    def get_provider(self, config: AppConfig):
        mode = (config.auth_mode or "api_key").strip().lower()
        if mode == "oauth":
            return self.oauth_provider
        if mode == "paid_pass":
            return self.paid_pass_provider
        return self.api_key_provider

    def is_ready(self, config: AppConfig) -> bool:
        return bool(self.get_provider(config).is_ready(config))

    def transcribe_wav(
        self,
        wav_bytes: bytes,
        config: AppConfig,
        duration_sec: float = 0.0,
    ) -> TranscriptionResult:
        return self.get_provider(config).transcribe_wav(wav_bytes, config, duration_sec=duration_sec)


__all__ = [
    "BASE_URL",
    "FILES_UPLOAD_URL",
    "HOURLY_COST_USD",
    "INLINE_LIMIT_BYTES",
    "INTERACTIONS_URL",
    "MODEL_ID",
    "GeminiAPIError",
    "GeminiTranscriber",
    "ProviderError",
    "ProviderRouter",
    "TranscriptionResult",
    "build_auth_headers",
    "build_transcription_config",
    "classify_error",
    "estimate_cost_krw",
    "extract_interaction_text",
    "format_friendly_error",
    "get_language_codes",
]
