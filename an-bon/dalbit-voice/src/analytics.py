"""프라이버시 안전 초경량 익명 애널리틱스 (PostHog 기본 + GA4 선택, 비동기, 실패 무시)."""

from __future__ import annotations

import logging
import os
import sys
import threading
from typing import TYPE_CHECKING, Any, Callable

import requests

from src import __version__
from src.features import is_analytics_enabled_flag
from src.paths import is_frozen

if TYPE_CHECKING:
    from src.config import AppConfig

logger = logging.getLogger(__name__)

# 공개 배포 시 PostHog 공개 프로젝트 키(phc_...) 1줄만 주입하면 즉시 수집 시작.
# 비어 있으면 완전 No-op으로 동작하며 외부 요청을 전혀 보내지 않는다.
DEFAULT_POSTHOG_API_KEY = os.environ.get("DALBIT_POSTHOG_KEY", "")
DEFAULT_POSTHOG_HOST = os.environ.get("DALBIT_POSTHOG_HOST", "https://us.i.posthog.com")
DEFAULT_GA4_MEASUREMENT_ID = os.environ.get("DALBIT_GA4_MEASUREMENT_ID", "")
DEFAULT_GA4_API_SECRET = os.environ.get("DALBIT_GA4_API_SECRET", "")

# 코드 레벨 화이트리스트: 음성·텍스트·API 키·이메일·경로·PC명은 절대 전송 불가.
ALLOWED_PROP_KEYS: frozenset[str] = frozenset(
    {
        "app_version",
        "auth_mode",
        "trigger_mode",
        "transcription_mode",
        "language_mode",
        "duration_bucket",
        "duration_sec_rounded",
        "error_kind",
        "is_frozen",
        "os_platform",
        "step",
        "is_retry",
        "daily_req_count",
    }
)


def sanitize_properties(props: dict[str, Any] | None) -> dict[str, Any]:
    """화이트리스트에 포함된 익명 메타데이터만 통과시킨다."""
    cleaned: dict[str, Any] = {}
    if not isinstance(props, dict):
        return cleaned
    for key, value in props.items():
        if key not in ALLOWED_PROP_KEYS:
            continue
        if isinstance(value, (str, int, float, bool)):
            cleaned[key] = value
    return cleaned


def bucket_duration(seconds: float) -> str:
    sec = max(0.0, float(seconds))
    if sec < 5:
        return "0-5s"
    if sec < 15:
        return "5-15s"
    if sec < 30:
        return "15-30s"
    if sec < 60:
        return "30-60s"
    if sec < 180:
        return "1-3m"
    return "3m+"


class AnalyticsClient:
    """비동기·무에러·옵트아웃 지원 익명 사용 통계 클라이언트."""

    def __init__(
        self,
        get_config: Callable[[], "AppConfig"],
        posthog_api_key: str | None = None,
        posthog_host: str | None = None,
        ga4_measurement_id: str | None = None,
        ga4_api_secret: str | None = None,
        async_send: bool = True,
    ) -> None:
        self._get_config = get_config
        self.posthog_api_key = (
            DEFAULT_POSTHOG_API_KEY if posthog_api_key is None else posthog_api_key
        ).strip()
        self.posthog_host = (
            DEFAULT_POSTHOG_HOST if posthog_host is None else posthog_host
        ).strip().rstrip("/")
        self.ga4_measurement_id = (
            DEFAULT_GA4_MEASUREMENT_ID if ga4_measurement_id is None else ga4_measurement_id
        ).strip()
        self.ga4_api_secret = (
            DEFAULT_GA4_API_SECRET if ga4_api_secret is None else ga4_api_secret
        ).strip()
        self._async_send = async_send

    def is_configured(self) -> bool:
        has_posthog = bool(self.posthog_api_key and self.posthog_host)
        has_ga4 = bool(self.ga4_measurement_id and self.ga4_api_secret)
        return has_posthog or has_ga4

    def track(self, event: str, props: dict[str, Any] | None = None) -> None:
        if not is_analytics_enabled_flag():
            return
        if not self.is_configured():
            return
        try:
            cfg = self._get_config()
            if not getattr(cfg, "analytics_enabled", True):
                return
            distinct_id = str(getattr(cfg, "install_id", "") or "anonymous")
        except Exception:
            return

        base_props = {
            "app_version": __version__,
            "auth_mode": getattr(cfg, "auth_mode", ""),
            "is_frozen": is_frozen(),
            "os_platform": sys.platform,
        }
        merged = sanitize_properties({**base_props, **(props or {})})

        if self._async_send:
            threading.Thread(
                target=self._send_safe,
                args=(event, distinct_id, merged),
                daemon=True,
            ).start()
        else:
            self._send_safe(event, distinct_id, merged)

    def _send_safe(self, event: str, distinct_id: str, props: dict[str, Any]) -> None:
        if self.posthog_api_key and self.posthog_host:
            try:
                requests.post(
                    f"{self.posthog_host}/capture/",
                    json={
                        "api_key": self.posthog_api_key,
                        "event": event,
                        "distinct_id": distinct_id,
                        "properties": props,
                    },
                    timeout=3.0,
                )
            except Exception as exc:
                logger.debug("PostHog 이벤트 전송 무시(%s): %s", event, exc)

        if self.ga4_measurement_id and self.ga4_api_secret:
            try:
                url = (
                    f"https://www.google-analytics.com/mp/collect"
                    f"?measurement_id={self.ga4_measurement_id}"
                    f"&api_secret={self.ga4_api_secret}"
                )
                requests.post(
                    url,
                    json={
                        "client_id": distinct_id,
                        "events": [{"name": event[:40], "params": props}],
                    },
                    timeout=3.0,
                )
            except Exception as exc:
                logger.debug("GA4 이벤트 전송 무시(%s): %s", event, exc)
