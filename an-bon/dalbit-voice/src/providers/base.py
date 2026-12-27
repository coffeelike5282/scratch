"""음성 변환 프로바이더 공통 인터페이스 및 에러 분류 유틸리티."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

import requests

if TYPE_CHECKING:
    from src.config import AppConfig

BASE_URL = "https://generativelanguage.googleapis.com"
INTERACTIONS_URL = f"{BASE_URL}/v1beta/interactions"
FILES_UPLOAD_URL = f"{BASE_URL}/upload/v1beta/files"
MODEL_ID = "gemini-transcribe-1"
INLINE_LIMIT_BYTES = 10 * 1024 * 1024  # 10MB 이하 인라인 base64 전송
HOURLY_COST_USD = 0.19  # gemini-transcribe-1 기준 시간당 약 $0.19


class GeminiAPIError(RuntimeError):
    """Gemini 또는 프록시 REST API HTTP 오류."""

    def __init__(self, status_code: int, message: str) -> None:
        self.status_code = status_code
        super().__init__(f"HTTP {status_code}: {message}")


class ProviderError(RuntimeError):
    """HUD 초간결 문구(13자 이내)와 트레이 상세 안내를 담는 구조화 오류."""

    def __init__(
        self,
        error_kind: str,
        hud_message: str,
        detail_message: str,
        status_code: int | None = None,
        retryable: bool = False,
    ) -> None:
        self.error_kind = error_kind
        self.hud_message = hud_message
        self.detail_message = detail_message
        self.status_code = status_code
        self.retryable = retryable
        super().__init__(detail_message)


@dataclass
class TranscriptionResult:
    text: str
    duration_sec: float = 0.0
    provider_id: str = "api_key"
    remaining_minutes: float | None = None


class TranscriptionProvider(Protocol):
    provider_id: str

    def is_ready(self, config: "AppConfig") -> bool:
        ...

    def transcribe_wav(
        self,
        wav_bytes: bytes,
        config: "AppConfig",
        duration_sec: float = 0.0,
    ) -> TranscriptionResult:
        ...


def get_language_codes(language_mode: str) -> list[str]:
    if language_mode == "ko_en":
        return ["ko-KR", "en-US"]
    if language_mode == "ko":
        return ["ko-KR"]
    return []


def build_transcription_config(config: "AppConfig") -> dict[str, Any]:
    """gemini-transcribe-1 Interactions API용 transcription_config 딕셔너리를 생성한다."""
    from src.config import normalize_vocabulary

    tc: dict[str, Any] = {
        "language_codes": get_language_codes(config.language_mode),
        "mode": "smart" if config.transcription_mode == "smart" else {"type": "verbatim"},
    }
    vocab = normalize_vocabulary(config.custom_vocabulary or [])
    if vocab:
        tc["custom_vocabulary"] = vocab
    return tc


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

    direct = payload.get("output_text")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()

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

    outputs = payload.get("outputs")
    out_texts = _extract_texts_from_items(outputs)
    if out_texts:
        return " ".join(t.strip() for t in out_texts if t and t.strip()).strip()

    return ""


def parse_http_error_message(resp: requests.Response) -> str:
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


def classify_error(exc: Exception, auth_mode: str = "api_key") -> tuple[str, str, str, bool]:
    """예외를 (hud_short_msg[<=13자], detail_msg, error_kind, retryable)로 분류한다."""
    if isinstance(exc, ProviderError):
        return exc.hud_message, exc.detail_message, exc.error_kind, exc.retryable

    if isinstance(exc, requests.exceptions.Timeout):
        return (
            "요청 시간 초과",
            "응답 시간이 초과되었습니다. 잠시 후 트레이 메뉴에서 '실패한 마지막 녹음 다시 변환'을 눌러 주세요.",
            "timeout",
            True,
        )

    if isinstance(exc, requests.exceptions.ConnectionError):
        return (
            "인터넷 연결 없음",
            "인터넷 연결을 확인한 뒤 트레이 메뉴에서 '실패한 마지막 녹음 다시 변환'을 눌러 주세요.",
            "network",
            True,
        )

    if isinstance(exc, PermissionError):
        if auth_mode == "api_key":
            return (
                "API 키 확인 필요",
                str(exc) or "Gemini API 키 설정이 필요합니다. 설정 창에서 키를 입력해 주세요.",
                "auth",
                False,
            )
        return (
            "로그인 만료됨",
            str(exc) or "로그인이 필요합니다. 설정 창에서 다시 로그인해 주세요.",
            "auth",
            False,
        )

    if isinstance(exc, GeminiAPIError):
        if exc.status_code == 402:
            return (
                "패스 잔여시간 부족",
                "달빛 패스 이번 달 잔여 시간이 모두 소진되었습니다. 구독 관리 또는 무료 API 키 모드를 이용해 주세요.",
                "quota_402",
                False,
            )
        if exc.status_code == 401:
            if auth_mode == "api_key":
                return (
                    "API 키 확인 필요",
                    "Gemini API 키가 유효하지 않습니다. 설정 창에서 API 키를 다시 확인해 주세요.",
                    "auth",
                    False,
                )
            return (
                "로그인 만료됨",
                "인증이 만료되었거나 유효하지 않습니다. 설정 창에서 다시 로그인해 주세요.",
                "auth",
                False,
            )
        if exc.status_code == 403:
            if auth_mode == "api_key":
                return (
                    "접근 권한 없음",
                    "API 키 권한이 없습니다. Google AI Studio에서 키 상태와 Generative Language API 활성화를 확인해 주세요.",
                    "permission",
                    False,
                )
            return (
                "접근 권한 없음",
                "접근 권한이 없습니다. Generative Language API 활성화 및 테스트 사용자 등록을 확인해 주세요.",
                "permission",
                False,
            )
        if exc.status_code == 429:
            if auth_mode == "api_key":
                return (
                    "오늘 무료 한도 초과",
                    "무료 API 호출 한도에 도달했습니다. 잠시 후 트레이에서 재시도하거나 한국시간 오후 4~5시 초기화 후 이용해 주세요.",
                    "quota_429",
                    True,
                )
            return (
                "API 한도 초과",
                "API 호출 한도를 초과했습니다. 잠시 후 트레이 메뉴에서 마지막 녹음을 재시도해 주세요.",
                "quota_429",
                True,
            )
        msg = str(exc)
        short_detail = msg[:120] + "..." if len(msg) > 120 else msg
        return ("변환 오류 발생", short_detail, "other", False)

    msg = str(exc)
    lower = msg.lower()
    if "timeout" in lower or "timed out" in lower:
        return (
            "요청 시간 초과",
            "응답 시간이 초과되었습니다. 잠시 후 트레이 메뉴에서 '실패한 마지막 녹음 다시 변환'을 눌러 주세요.",
            "timeout",
            True,
        )
    if any(tok in lower for tok in ("connection", "network", "dns", "nameresolution", "offline", "getaddrinfo")):
        return (
            "인터넷 연결 없음",
            "인터넷 연결을 확인한 뒤 트레이 메뉴에서 '실패한 마지막 녹음 다시 변환'을 눌러 주세요.",
            "network",
            True,
        )
    if "429" in lower or "quota" in lower or "resource_exhausted" in lower:
        return (
            "오늘 무료 한도 초과" if auth_mode == "api_key" else "API 한도 초과",
            "API 호출 한도에 도달했습니다. 잠시 후 재시도하거나 오후 4~5시 초기화 후 이용해 주세요.",
            "quota_429",
            True,
        )
    if "401" in lower or "unauthenticated" in lower or "api_key_invalid" in lower:
        return (
            "API 키 확인 필요" if auth_mode == "api_key" else "로그인 만료됨",
            "인증 정보를 확인해 주세요.",
            "auth",
            False,
        )
    if "403" in lower or "permission" in lower:
        return (
            "접근 권한 없음",
            "접근 권한이 없습니다. API 키 또는 프로젝트 권한을 확인해 주세요.",
            "permission",
            False,
        )
    if "400" in lower and "api key" in lower:
        return (
            "API 키 확인 필요",
            "Gemini API 키 형식이 올바르지 않습니다. AI Studio에서 발급한 키를 다시 확인해 주세요.",
            "auth",
            False,
        )
    trimmed = msg[:120] + "..." if len(msg) > 120 else msg
    return ("변환 오류 발생", f"변환 오류: {trimmed}", "other", False)


def format_friendly_error(exc: Exception, auth_mode: str = "oauth") -> str:
    _, detail, _, _ = classify_error(exc, auth_mode=auth_mode)
    return detail
