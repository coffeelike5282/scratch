"""달빛 보이스 중앙 피처 플래그 및 환경변수 오버라이드."""

from __future__ import annotations

import os

# 사업자 등록 및 온라인 결제 준비 완료 전까지 유료 패스 UI만 숨김 처리.
# 준비 완료 시 아래 상수를 True로 변경하거나, 테스트 시 환경변수 DALBIT_ENABLE_PAID_UI=1 사용.
ENABLE_PAID_PASS_UI: bool = False
ENABLE_OAUTH_ADVANCED_UI: bool = True
ENABLE_FREE_QUOTA_GUIDE: bool = True
ENABLE_ONBOARDING_WIZARD: bool = True
ENABLE_ANALYTICS: bool = True


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    val = raw.strip().lower()
    if val in ("1", "true", "yes", "on"):
        return True
    if val in ("0", "false", "no", "off"):
        return False
    return default


def is_paid_pass_ui_enabled() -> bool:
    return _env_bool("DALBIT_ENABLE_PAID_UI", ENABLE_PAID_PASS_UI)


def is_oauth_advanced_ui_enabled() -> bool:
    return _env_bool("DALBIT_ENABLE_OAUTH_UI", ENABLE_OAUTH_ADVANCED_UI)


def is_free_quota_guide_enabled() -> bool:
    return _env_bool("DALBIT_ENABLE_FREE_QUOTA_GUIDE", ENABLE_FREE_QUOTA_GUIDE)


def is_onboarding_enabled() -> bool:
    return _env_bool("DALBIT_ENABLE_ONBOARDING", ENABLE_ONBOARDING_WIZARD)


def is_analytics_enabled_flag() -> bool:
    return _env_bool("DALBIT_ENABLE_ANALYTICS", ENABLE_ANALYTICS)
