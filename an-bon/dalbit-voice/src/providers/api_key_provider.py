"""Google AI Studio 무료/유료 API 키(x-goog-api-key) 기반 gemini-transcribe-1 프로바이더."""

from __future__ import annotations

import base64
import logging
from typing import TYPE_CHECKING, Any

import requests

from src.providers.base import (
    BASE_URL,
    FILES_UPLOAD_URL,
    INLINE_LIMIT_BYTES,
    INTERACTIONS_URL,
    MODEL_ID,
    GeminiAPIError,
    TranscriptionResult,
    build_transcription_config,
    classify_error,
    extract_interaction_text,
    parse_http_error_message,
)

if TYPE_CHECKING:
    from src.config import AppConfig

logger = logging.getLogger(__name__)


def validate_api_key_format(raw_key: str) -> bool:
    """Google AI Studio Gemini API 키(AIza...) 기본 형식을 검사한다."""
    key = (raw_key or "").strip()
    if len(key) < 30 or len(key) > 80:
        return False
    if not key.startswith("AIza"):
        return False
    if any(ch.isspace() for ch in key):
        return False
    return True


def build_api_key_headers(api_key: str) -> dict[str, str]:
    return {
        "x-goog-api-key": api_key.strip(),
        "Content-Type": "application/json",
    }


class ApiKeyProvider:
    """일반 공개 배포 기본값: 본인 Gemini API 키로 직접 호출."""

    provider_id = "api_key"

    def __init__(self, http_client: Any | None = None) -> None:
        self._http = http_client

    def _client(self) -> Any:
        return requests if self._http is None else self._http

    def is_ready(self, config: "AppConfig") -> bool:
        return bool(config.get_api_key())

    def _upload_audio_resumable(self, wav_bytes: bytes, api_key: str) -> tuple[str, str]:
        http = self._client()
        start_headers = {
            "x-goog-api-key": api_key,
            "X-Goog-Upload-Protocol": "resumable",
            "X-Goog-Upload-Command": "start",
            "X-Goog-Upload-Header-Content-Length": str(len(wav_bytes)),
            "X-Goog-Upload-Header-Content-Type": "audio/wav",
            "Content-Type": "application/json",
        }
        init_resp = http.post(
            FILES_UPLOAD_URL,
            headers=start_headers,
            json={"file": {"display_name": "dalbit_voice_recording.wav"}},
            timeout=30,
        )
        if not init_resp.ok:
            raise GeminiAPIError(init_resp.status_code, parse_http_error_message(init_resp))

        upload_url = init_resp.headers.get("X-Goog-Upload-URL") or init_resp.headers.get("x-goog-upload-url")
        if not upload_url:
            raise RuntimeError("파일 업로드 URL을 받지 못했습니다.")

        upload_headers = {
            "Content-Length": str(len(wav_bytes)),
            "X-Goog-Upload-Offset": "0",
            "X-Goog-Upload-Command": "upload, finalize",
        }
        fin_resp = http.post(upload_url, headers=upload_headers, data=wav_bytes, timeout=120)
        if not fin_resp.ok:
            raise GeminiAPIError(fin_resp.status_code, parse_http_error_message(fin_resp))

        file_info = fin_resp.json().get("file") or fin_resp.json()
        uri = str(file_info.get("uri") or "")
        name = str(file_info.get("name") or "")
        if not uri:
            raise RuntimeError("업로드된 오디오 파일 URI가 비어 있습니다.")
        return uri, name

    def _delete_uploaded_file(self, file_name: str, api_key: str) -> None:
        if not file_name:
            return
        try:
            self._client().delete(
                f"{BASE_URL}/v1beta/{file_name}",
                headers={"x-goog-api-key": api_key},
                timeout=15,
            )
        except Exception:
            pass

    def transcribe_wav(
        self,
        wav_bytes: bytes,
        config: "AppConfig",
        duration_sec: float = 0.0,
    ) -> TranscriptionResult:
        if not wav_bytes:
            return TranscriptionResult(text="", duration_sec=duration_sec, provider_id=self.provider_id)

        api_key = config.get_api_key()
        if not api_key:
            raise PermissionError("Gemini API 키가 설정되지 않았습니다.")

        headers = build_api_key_headers(api_key)
        tc = build_transcription_config(config)
        http = self._client()
        uploaded_name = ""
        try:
            if len(wav_bytes) <= INLINE_LIMIT_BYTES:
                audio_b64 = base64.b64encode(wav_bytes).decode("ascii")
                input_item: dict[str, Any] = {
                    "type": "audio",
                    "data": audio_b64,
                    "mime_type": "audio/wav",
                }
            else:
                file_uri, uploaded_name = self._upload_audio_resumable(wav_bytes, api_key)
                input_item = {
                    "type": "audio",
                    "uri": file_uri,
                    "mime_type": "audio/wav",
                }

            body = {
                "model": MODEL_ID,
                "input": [input_item],
                "generation_config": {"transcription_config": tc},
                "store": False,
            }
            resp = http.post(INTERACTIONS_URL, headers=headers, json=body, timeout=60)
            if not resp.ok:
                raise GeminiAPIError(resp.status_code, parse_http_error_message(resp))
            text = extract_interaction_text(resp.json())
            return TranscriptionResult(
                text=text,
                duration_sec=duration_sec,
                provider_id=self.provider_id,
            )
        finally:
            if uploaded_name:
                self._delete_uploaded_file(uploaded_name, api_key)

    @staticmethod
    def test_connection(api_key: str, http_client: Any | None = None) -> tuple[bool, str]:
        cleaned = (api_key or "").strip()
        if not cleaned:
            return False, "Google AI Studio에서 발급한 API 키를 입력해 주세요."
        if not validate_api_key_format(cleaned):
            return False, "API 키 형식을 확인해 주세요 (보통 'AIza'로 시작합니다)."
        http = requests if http_client is None else http_client
        try:
            resp = http.get(
                f"{BASE_URL}/v1beta/models/{MODEL_ID}",
                headers={"x-goog-api-key": cleaned},
                timeout=15,
            )
            if not resp.ok:
                raise GeminiAPIError(resp.status_code, parse_http_error_message(resp))
            data = resp.json()
            display = data.get("displayName") or MODEL_ID
            return True, f"무료 API 키 연결 성공! ({display})"
        except Exception as exc:
            logger.warning("API 키 연결 테스트 실패: %s", exc)
            _, detail, _, _ = classify_error(exc, auth_mode="api_key")
            return False, detail
