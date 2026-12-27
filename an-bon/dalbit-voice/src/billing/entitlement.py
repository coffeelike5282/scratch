"""유료 월정액 패스 플랜 카탈로그 및 프록시 서버 구독 연동 클라이언트."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import requests

from src import __version__

DEFAULT_PASS_API_BASE_URL = "https://api.dalbitvoice.com/v1"
DEFAULT_WEB_BASE_URL = "https://dalbitvoice.com"


class PlanTier:
    FREE_BYOK = "free_byok"
    PASS_STARTER = "pass_starter"
    PASS_PRO = "pass_pro"


PLAN_CATALOG: dict[str, dict[str, Any]] = {
    PlanTier.FREE_BYOK: {
        "name": "무료 · 내 API 키",
        "price_krw": 0,
        "monthly_limit_minutes": 0,
        "description": "본인 Google AI Studio 무료 API 키 사용",
    },
    PlanTier.PASS_STARTER: {
        "name": "달빛 패스 Starter",
        "price_krw": 4900,
        "monthly_limit_minutes": 1200,  # 월 20시간
        "description": "API 키 설정 없이 월 20시간 즉시 사용",
    },
    PlanTier.PASS_PRO: {
        "name": "달빛 패스 Pro",
        "price_krw": 9900,
        "monthly_limit_minutes": 3600,  # 월 60시간
        "description": "API 키 설정 없이 월 60시간 넉넉하게 사용",
    },
}


@dataclass
class EntitlementState:
    plan_tier: str = PlanTier.FREE_BYOK
    status: str = "inactive"  # "inactive" | "active" | "expired"
    monthly_limit_minutes: float = 0.0
    used_minutes: float = 0.0
    remaining_minutes: float = 0.0
    expires_at: str = ""
    account_label: str = ""

    @property
    def plan_display_name(self) -> str:
        info = PLAN_CATALOG.get(self.plan_tier)
        return str(info["name"]) if info else self.plan_tier

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EntitlementState":
        if not isinstance(data, dict):
            return cls()
        return cls(
            plan_tier=str(data.get("plan_tier") or PlanTier.FREE_BYOK),
            status=str(data.get("status") or "inactive"),
            monthly_limit_minutes=float(data.get("monthly_limit_minutes") or 0.0),
            used_minutes=float(data.get("used_minutes") or 0.0),
            remaining_minutes=float(data.get("remaining_minutes") or 0.0),
            expires_at=str(data.get("expires_at") or ""),
            account_label=str(data.get("account_label") or ""),
        )


def _extract_error(resp: requests.Response) -> str:
    try:
        body = resp.json()
        err = body.get("error") or body.get("message") or body
        if isinstance(err, dict):
            return str(err.get("message") or err)
        return str(err)
    except Exception:
        return (resp.text or resp.reason or "Unknown error").strip()


class PassBillingClient:
    """달빛 보이스 유료 패스 프록시 서버 연동 클라이언트."""

    def __init__(
        self,
        base_url: str = DEFAULT_PASS_API_BASE_URL,
        web_base_url: str = DEFAULT_WEB_BASE_URL,
    ) -> None:
        self.base_url = (base_url or DEFAULT_PASS_API_BASE_URL).strip().rstrip("/")
        self.web_base_url = (web_base_url or DEFAULT_WEB_BASE_URL).strip().rstrip("/")

    def activate_license(self, license_key: str, install_id: str) -> tuple[str, EntitlementState]:
        key = (license_key or "").strip()
        if not key:
            raise ValueError("라이선스 키를 입력해 주세요.")
        resp = requests.post(
            f"{self.base_url}/auth/activate",
            json={
                "license_key": key,
                "install_id": install_id,
                "app_version": __version__,
            },
            timeout=20,
        )
        if not resp.ok:
            raise RuntimeError(f"HTTP {resp.status_code}: {_extract_error(resp)}")
        payload = resp.json()
        pass_token = str(payload.get("pass_token") or "").strip()
        if not pass_token:
            raise RuntimeError("서버에서 패스 인증 토큰을 받지 못했습니다.")
        ent = EntitlementState.from_dict(payload.get("entitlement") or {})
        return pass_token, ent

    def fetch_entitlement(self, pass_token: str) -> EntitlementState:
        token = (pass_token or "").strip()
        if not token:
            raise PermissionError("달빛 패스 로그인이 필요합니다.")
        resp = requests.get(
            f"{self.base_url}/me/entitlement",
            headers={"Authorization": f"Bearer {token}"},
            timeout=15,
        )
        if not resp.ok:
            raise RuntimeError(f"HTTP {resp.status_code}: {_extract_error(resp)}")
        return EntitlementState.from_dict(resp.json())

    def get_checkout_url(self, plan_tier: str, install_id: str) -> str:
        qs = urlencode({"plan": plan_tier, "install_id": install_id, "v": __version__})
        return f"{self.web_base_url}/pricing?{qs}"

    def get_portal_url(self, install_id: str) -> str:
        qs = urlencode({"install_id": install_id})
        return f"{self.web_base_url}/account?{qs}"
