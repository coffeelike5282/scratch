"""Google Gemini Transcribe 1 (v1beta Interactions API) 변환 모듈."""

from __future__ import annotations

import base64
import logging
import os
import tempfile
from typing import Any

from src.config import AppConfig, normalize_vocabulary

logger = logging.getLogger(__name__)

MODEL_ID = "gemini-transcribe-1"
INLINE_LIMIT_BYTES = 10 * 1024 * 1024  # 10MB 이하 인라인 base64 전송
HOURLY_COST_USD = 0.19  # gemini-transcribe-1 기준 시간당 약 $0.19


def get_language_codes(language_mode: str) -> list[str]:
    if language_mode == "ko_en":
        return ["ko-KR", "en-US"]
    if language_mode == "ko":
        return ["ko-KR"]
    return []


def build_transcription_config(config: AppConfig) -> dict[str, Any]:
    """gemini-transcribe-1 Interactions API용 transcription_config 딕셔너리를 생성한다."""
    tc: dict[str, Any] = {
        "language_codes": get_language_codes(config.language_mode),
        "mode": "smart" if config.transcription_mode == "smart" else {"type": "verbatim"},
    }
    vocab = normalize_vocabulary(config.custom_vocabulary or [])
    if vocab:
        tc["custom_vocabulary"] = vocab
    return tc


def estimate_cost_krw(total_seconds: float, krw_rate: float = 1450.0) -> tuple[float, int]:
    """누적 발화 시간(초)에 따른 예상 API 비용(USD, KRW)을 반환한다."""
    seconds = max(0.0, float(total_seconds))
    usd = (seconds / 3600.0) * HOURLY_COST_USD
    krw = int(round(usd * krw_rate))
    return usd, krw


def format_friendly_error(exc: Exception) -> str:
    msg = str(exc)
    lower = msg.lower()
    if "api_key" in lower or "api key" in lower or "401" in lower or "unauthenticated" in lower:
        return "API 키가 유효하지 않습니다. 설정에서 키를 확인해 주세요."
    if "403" in lower or "permission" in lower:
        return "API 접근 권한이 없습니다. 결제/권한 설정을 확인해 주세요."
    if "429" in lower or "quota" in lower or "resource_exhausted" in lower:
        return "API 호출 한도를 초과했습니다. 잠시 후 다시 시도해 주세요."
    if "timeout" in lower or "connect" in lower or "network" in lower or "dns" in lower:
        return "네트워크 연결에 실패했습니다. 인터넷 상태를 확인해 주세요."
    if len(msg) > 120:
        msg = msg[:120] + "..."
    return f"변환 오류: {msg}"


class GeminiTranscriber:
    """gemini-transcribe-1 클라우드 STT 클라이언트 래퍼."""

    def __init__(self, api_key: str) -> None:
        self._api_key = ""
        self._client = None
        if api_key.strip():
            self.set_api_key(api_key)

    def set_api_key(self, api_key: str) -> None:
        key = (api_key or "").strip()
        if key == self._api_key and self._client is not None:
            return
        self._api_key = key
        if not key:
            self._client = None
            return
        from google import genai

        self._client = genai.Client(
            api_key=key,
            http_options={"api_version": "v1beta"},
        )

    def _ensure_client(self, config: AppConfig):
        key = config.effective_api_key()
        if not key:
            raise ValueError("Gemini API 키가 설정되지 않았습니다. 설정에서 입력해 주세요.")
        self.set_api_key(key)
        return self._client

    def transcribe_wav(self, wav_bytes: bytes, config: AppConfig) -> str:
        """WAV 바이트를 gemini-transcribe-1로 변환해 텍스트를 반환한다."""
        if not wav_bytes:
            return ""
        client = self._ensure_client(config)
        tc = build_transcription_config(config)

        if len(wav_bytes) <= INLINE_LIMIT_BYTES:
            audio_b64 = base64.b64encode(wav_bytes).decode("ascii")
            response = client.interactions.create(
                model=MODEL_ID,
                input=[
                    {
                        "type": "audio",
                        "data": audio_b64,
                        "mime_type": "audio/wav",
                    }
                ],
                generation_config={"transcription_config": tc},
                store=False,
            )
            return (response.output_text or "").strip()

        # 10MB 초과 장시간 녹음은 Files API 업로드 후 정리
        tmp_path = ""
        uploaded = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                tf.write(wav_bytes)
                tmp_path = tf.name
            uploaded = client.files.upload(
                file=tmp_path,
                config={"mime_type": "audio/wav"},
            )
            response = client.interactions.create(
                model=MODEL_ID,
                input=[
                    {
                        "type": "audio",
                        "uri": uploaded.uri,
                        "mime_type": getattr(uploaded, "mime_type", None) or "audio/wav",
                    }
                ],
                generation_config={"transcription_config": tc},
                store=False,
            )
            return (response.output_text or "").strip()
        finally:
            if uploaded is not None:
                try:
                    client.files.delete(name=uploaded.name)
                except Exception:
                    pass
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass

    @staticmethod
    def test_connection(api_key: str) -> tuple[bool, str]:
        """API 키와 gemini-transcribe-1 모델 접근 가능 여부를 확인한다."""
        key = (api_key or "").strip()
        if not key:
            return False, "API 키를 먼저 입력해 주세요."
        try:
            from google import genai

            client = genai.Client(
                api_key=key,
                http_options={"api_version": "v1beta"},
            )
            info = client.models.get(model=MODEL_ID)
            display = getattr(info, "display_name", None) or MODEL_ID
            return True, f"연결 성공! ({display})"
        except Exception as exc:
            logger.warning("API 연결 테스트 실패: %s", exc)
            return False, format_friendly_error(exc)
