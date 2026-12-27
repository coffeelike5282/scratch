"""Google OAuth 2.0 Bearer 토큰 기반 gemini-transcribe-1 프로바이더 (고급/기존 사용자)."""

from __future__ import annotations

import base64
import logging
from typing import TYPE_CHECKING, Any

import requests

from src.oauth import OAuthManager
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


def build_auth_headers(access_token: str, quota_project_id: str = "") -> dict[str, str]:
    """OAuth Bearer 토큰과 선택적 쿼터 프로젝트 헤더를 구성한다."""
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    project_id = (quota_project_id or "").strip()
    if project_id:
        headers["x-goog-user-project"] = project_id
    return headers


class OAuthProvider:
    """Google OAuth 2.0 Bearer 토큰 + x-goog-user-project 프로바이더."""

    provider_id = "oauth"

    def __init__(self, oauth: OAuthManager, http_client: Any | None = None) -> None:
        self.oauth = oauth
        self._http = http_client

    def _client(self) -> Any:
        return requests if self._http is None else self._http

    def is_ready(self, config: "AppConfig") -> bool:
        return self.oauth.is_logged_in()

    def _upload_audio_resumable(self, wav_bytes: bytes, headers: dict[str, str]) -> tuple[str, str]:
        http = self._client()
        start_headers = {
            "Authorization": headers["Authorization"],
            "X-Goog-Upload-Protocol": "resumable",
            "X-Goog-Upload-Command": "start",
            "X-Goog-Upload-Header-Content-Length": str(len(wav_bytes)),
            "X-Goog-Upload-Header-Content-Type": "audio/wav",
            "Content-Type": "application/json",
        }
        if "x-goog-user-project" in headers:
            start_headers["x-goog-user-project"] = headers["x-goog-user-project"]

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

    def _delete_uploaded_file(self, file_name: str, headers: dict[str, str]) -> None:
        if not file_name:
            return
        try:
            del_headers = {"Authorization": headers["Authorization"]}
            if "x-goog-user-project" in headers:
                del_headers["x-goog-user-project"] = headers["x-goog-user-project"]
            self._client().delete(f"{BASE_URL}/v1beta/{file_name}", headers=del_headers, timeout=15)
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

        access_token = self.oauth.get_access_token()
        headers = build_auth_headers(access_token, config.effective_quota_project_id())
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
                file_uri, uploaded_name = self._upload_audio_resumable(wav_bytes, headers)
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
                self._delete_uploaded_file(uploaded_name, headers)

    @staticmethod
    def test_connection(
        oauth: OAuthManager,
        quota_project_id: str = "",
        http_client: Any | None = None,
    ) -> tuple[bool, str]:
        if not oauth.is_logged_in():
            return False, "먼저 Google 계정으로 로그인해 주세요."
        http = requests if http_client is None else http_client
        try:
            access_token = oauth.get_access_token()
            headers = build_auth_headers(access_token, quota_project_id)
            resp = http.get(f"{BASE_URL}/v1beta/models/{MODEL_ID}", headers=headers, timeout=15)
            if not resp.ok:
                raise GeminiAPIError(resp.status_code, parse_http_error_message(resp))
            data = resp.json()
            display = data.get("displayName") or MODEL_ID
            return True, f"OAuth 연결 성공! ({display})"
        except Exception as exc:
            logger.warning("OAuth 연결 테스트 실패: %s", exc)
            _, detail, _, _ = classify_error(exc, auth_mode="oauth")
            return False, detail
