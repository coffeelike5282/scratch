"""달빛 패스(유료 월정액 프록시 서버) 음성 변환 프로바이더 (UI 기본 숨김)."""

from __future__ import annotations

import base64
import logging
from typing import TYPE_CHECKING, Any

import requests

from src import __version__
from src.billing.entitlement import DEFAULT_PASS_API_BASE_URL, PassBillingClient
from src.providers.base import (
    GeminiAPIError,
    TranscriptionResult,
    build_transcription_config,
    classify_error,
    parse_http_error_message,
)

if TYPE_CHECKING:
    from src.config import AppConfig

logger = logging.getLogger(__name__)


class PaidPassProvider:
    """달빛 보이스 프록시 서버(POST /v1/transcribe) 연동 프로바이더."""

    provider_id = "paid_pass"

    def __init__(self, http_client: Any | None = None) -> None:
        self._http = http_client

    def _client(self) -> Any:
        return requests if self._http is None else self._http

    def is_ready(self, config: "AppConfig") -> bool:
        return bool(config.get_pass_token())

    def transcribe_wav(
        self,
        wav_bytes: bytes,
        config: "AppConfig",
        duration_sec: float = 0.0,
    ) -> TranscriptionResult:
        if not wav_bytes:
            return TranscriptionResult(text="", duration_sec=duration_sec, provider_id=self.provider_id)

        pass_token = config.get_pass_token()
        if not pass_token:
            raise PermissionError("달빛 패스 로그인이 필요합니다.")

        base_url = (config.pass_api_base_url or DEFAULT_PASS_API_BASE_URL).strip().rstrip("/")
        headers = {
            "Authorization": f"Bearer {pass_token}",
            "X-Dalbit-Install-Id": config.install_id or "",
            "X-Dalbit-Version": __version__,
            "Content-Type": "application/json",
        }
        payload = {
            "audio_base64": base64.b64encode(wav_bytes).decode("ascii"),
            "mime_type": "audio/wav",
            "transcription_config": build_transcription_config(config),
        }
        resp = self._client().post(f"{base_url}/transcribe", headers=headers, json=payload, timeout=60)
        if not resp.ok:
            raise GeminiAPIError(resp.status_code, parse_http_error_message(resp))

        data = resp.json()
        text = str(data.get("text") or "").strip()
        rem_raw = data.get("remaining_minutes")
        rem_mins = float(rem_raw) if rem_raw is not None else None
        out_dur = float(data.get("duration_sec") or duration_sec)
        return TranscriptionResult(
            text=text,
            duration_sec=out_dur,
            provider_id=self.provider_id,
            remaining_minutes=rem_mins,
        )

    @staticmethod
    def test_connection(config: "AppConfig") -> tuple[bool, str]:
        pass_token = config.get_pass_token()
        if not pass_token:
            return False, "먼저 달빛 패스 라이선스 키로 로그인해 주세요."
        try:
            client = PassBillingClient(base_url=config.pass_api_base_url)
            ent = client.fetch_entitlement(pass_token)
            return True, f"달빛 패스 연결 성공! ({ent.plan_display_name} · 잔여 {ent.remaining_minutes:.0f}분)"
        except Exception as exc:
            logger.warning("달빛 패스 연결 확인 실패: %s", exc)
            _, detail, _, _ = classify_error(exc, auth_mode="paid_pass")
            return False, detail
