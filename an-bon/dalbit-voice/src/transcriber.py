"""Google Gemini Transcribe 1 (OAuth 2.0 Bearer · v1beta Interactions REST) 변환 모듈."""

from __future__ import annotations

import base64
import logging
from typing import Any

import requests

from src.config import AppConfig, normalize_vocabulary
from src.oauth import OAuthManager

logger = logging.getLogger(__name__)

BASE_URL = "https://generativelanguage.googleapis.com"
INTERACTIONS_URL = f"{BASE_URL}/v1beta/interactions"
FILES_UPLOAD_URL = f"{BASE_URL}/upload/v1beta/files"
MODEL_ID = "gemini-transcribe-1"
INLINE_LIMIT_BYTES = 10 * 1024 * 1024  # 10MB 이하 인라인 base64 전송
HOURLY_COST_USD = 0.19  # gemini-transcribe-1 기준 시간당 약 $0.19


class GeminiAPIError(RuntimeError):
    """Gemini REST API HTTP 오류."""

    def __init__(self, status_code: int, message: str) -> None:
        self.status_code = status_code
        super().__init__(f"HTTP {status_code}: {message}")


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


def _extract_texts_from_items(items: Any) -> list[str]:
    texts: list[str] = []
    if not isinstance(items, list):
        return texts
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "text" and isinstance(item.get("text"), str):
            texts.append(item["text"])
        elif "text" in item and isinstance(item.get("text"), str) and "type" not in item:
            texts.append(item["text"])
    return texts


def extract_interaction_text(payload: dict[str, Any]) -> str:
    """Interactions API JSON 응답에서 최종 출력 텍스트를 추출한다."""
    if not isinstance(payload, dict):
        return ""

    # 1순위: output_text
    direct = payload.get("output_text")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()

    # 2순위: steps의 마지막 연속 model_output 스텝(thought 제외)
    steps = payload.get("steps")
    if isinstance(steps, list) and steps:
        collected: list[str] = []
        for step in reversed(steps):
            if not isinstance(step, dict):
                continue
            step_type = str(step.get("type") or "").lower()
            if step_type in ("thought", "thinking"):
                continue
            if step_type in ("model_output", "model", "assistant", ""):
                part_texts: list[str] = []
                for key in ("content", "contents", "parts", "outputs"):
                    val = step.get(key)
                    if isinstance(val, str):
                        part_texts.append(val)
                    elif isinstance(val, list):
                        part_texts.extend(_extract_texts_from_items(val))
                if not part_texts and isinstance(step.get("text"), str):
                    part_texts.append(step["text"])
                if part_texts:
                    collected = part_texts + collected
                    continue
            if collected:
                break
        if collected:
            return " ".join(t.strip() for t in collected if t and t.strip()).strip()

    # 3순위: outputs
    outputs = payload.get("outputs")
    out_texts = _extract_texts_from_items(outputs)
    if out_texts:
        return " ".join(t.strip() for t in out_texts if t and t.strip()).strip()

    return ""


def _parse_error_message(resp: requests.Response) -> str:
    try:
        body = resp.json()
        err = body.get("error")
        if isinstance(err, dict):
            return str(err.get("message") or body)
        if isinstance(err, str):
            return err
        return str(body)
    except Exception:
        return (resp.text or resp.reason or "Unknown error").strip()


def estimate_cost_krw(total_seconds: float, krw_rate: float = 1450.0) -> tuple[float, int]:
    """누적 발화 시간(초)에 따른 예상 API 비용(USD, KRW)을 반환한다."""
    seconds = max(0.0, float(total_seconds))
    usd = (seconds / 3600.0) * HOURLY_COST_USD
    krw = int(round(usd * krw_rate))
    return usd, krw


def format_friendly_error(exc: Exception) -> str:
    if isinstance(exc, PermissionError):
        return str(exc) or "Google 계정 로그인이 필요합니다."
    if isinstance(exc, GeminiAPIError):
        if exc.status_code == 401:
            return "OAuth 인증이 만료되었거나 유효하지 않습니다. 다시 로그인해 주세요."
        if exc.status_code == 403:
            return "접근 권한이 없습니다 (Generative Language API 활성화 및 테스트 사용자 등록 확인)."
        if exc.status_code == 429:
            return "API 호출 한도를 초과했습니다. 잠시 후 다시 시도해 주세요."
        msg = str(exc)
        return msg[:120] + "..." if len(msg) > 120 else msg

    msg = str(exc)
    lower = msg.lower()
    if "401" in lower or "unauthenticated" in lower:
        return "OAuth 인증이 만료되었습니다. 설정에서 다시 로그인해 주세요."
    if "403" in lower or "permission" in lower:
        return "접근 권한이 없습니다 (API 활성화 및 테스트 사용자 등록 확인)."
    if "429" in lower or "quota" in lower or "resource_exhausted" in lower:
        return "API 호출 한도를 초과했습니다. 잠시 후 다시 시도해 주세요."
    if "timeout" in lower or "connect" in lower or "network" in lower or "dns" in lower:
        return "네트워크 연결에 실패했습니다. 인터넷 상태를 확인해 주세요."
    if len(msg) > 120:
        msg = msg[:120] + "..."
    return f"변환 오류: {msg}"


class GeminiTranscriber:
    """OAuth 2.0 Bearer 토큰 기반 gemini-transcribe-1 REST 클라이언트."""

    def __init__(self, oauth: OAuthManager) -> None:
        self.oauth = oauth

    def _upload_audio_resumable(self, wav_bytes: bytes, headers: dict[str, str]) -> tuple[str, str]:
        """10MB 초과 WAV 데이터를 Files API Resumable Upload로 업로드하고 (uri, name)을 반환한다."""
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

        init_resp = requests.post(
            FILES_UPLOAD_URL,
            headers=start_headers,
            json={"file": {"display_name": "dalbit_voice_recording.wav"}},
            timeout=30,
        )
        if not init_resp.ok:
            raise GeminiAPIError(init_resp.status_code, _parse_error_message(init_resp))

        upload_url = init_resp.headers.get("X-Goog-Upload-URL") or init_resp.headers.get("x-goog-upload-url")
        if not upload_url:
            raise RuntimeError("파일 업로드 URL을 받지 못했습니다.")

        upload_headers = {
            "Content-Length": str(len(wav_bytes)),
            "X-Goog-Upload-Offset": "0",
            "X-Goog-Upload-Command": "upload, finalize",
        }
        fin_resp = requests.post(upload_url, headers=upload_headers, data=wav_bytes, timeout=120)
        if not fin_resp.ok:
            raise GeminiAPIError(fin_resp.status_code, _parse_error_message(fin_resp))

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
            requests.delete(f"{BASE_URL}/v1beta/{file_name}", headers=del_headers, timeout=15)
        except Exception:
            pass

    def transcribe_wav(self, wav_bytes: bytes, config: AppConfig) -> str:
        """WAV 바이트를 gemini-transcribe-1로 변환해 텍스트를 반환한다."""
        if not wav_bytes:
            return ""
        access_token = self.oauth.get_access_token()
        headers = build_auth_headers(access_token, config.effective_quota_project_id())
        tc = build_transcription_config(config)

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
            resp = requests.post(INTERACTIONS_URL, headers=headers, json=body, timeout=60)
            if not resp.ok:
                raise GeminiAPIError(resp.status_code, _parse_error_message(resp))
            return extract_interaction_text(resp.json())
        finally:
            if uploaded_name:
                self._delete_uploaded_file(uploaded_name, headers)

    @staticmethod
    def test_connection(oauth: OAuthManager, quota_project_id: str = "") -> tuple[bool, str]:
        """OAuth 토큰과 gemini-transcribe-1 모델 접근 가능 여부를 확인한다."""
        if not oauth.is_logged_in():
            return False, "먼저 Google 계정으로 로그인해 주세요."
        try:
            access_token = oauth.get_access_token()
            headers = build_auth_headers(access_token, quota_project_id)
            resp = requests.get(f"{BASE_URL}/v1beta/models/{MODEL_ID}", headers=headers, timeout=15)
            if not resp.ok:
                raise GeminiAPIError(resp.status_code, _parse_error_message(resp))
            data = resp.json()
            display = data.get("displayName") or MODEL_ID
            return True, f"OAuth 연결 성공! ({display})"
        except Exception as exc:
            logger.warning("OAuth 연결 테스트 실패: %s", exc)
            return False, format_friendly_error(exc)
