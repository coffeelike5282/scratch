"""설정(config.json), 기록(history.json), Windows 시작 프로그램 유틸리티."""

from __future__ import annotations

import json
import logging
import sys
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from src.billing.entitlement import DEFAULT_PASS_API_BASE_URL, PlanTier
from src.crypto import protect_secret, unprotect_secret
from src.oauth import DEFAULT_CLIENT_SECRET_PATH, extract_project_id_from_secret
from src.paths import (
    get_config_path,
    get_history_path,
    get_project_dir,
    is_frozen,
)
from src.quota import get_quota_day_key

logger = logging.getLogger(__name__)

PROJECT_DIR = get_project_dir()
CONFIG_PATH = get_config_path()
HISTORY_PATH = get_history_path()
AUTOSTART_SCRIPT_PATH = PROJECT_DIR / "start_dalbit_voice.vbs"
AUTOSTART_REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_REG_NAME = "DalbitVoice"

MAX_VOCABULARY_TERMS = 1000
MAX_HISTORY_ITEMS = 20

VALID_AUTH_MODES = ("api_key", "oauth", "paid_pass")

DEFAULT_VOCABULARY: list[str] = [
    "달빛 연구소",
    "달빛마루",
    "스레드",
    "Threads",
    "Antigravity",
    "Gemini",
    "Claude",
    "Firebase",
    "Supabase",
    "GitHub",
    "React",
    "PM2",
    "Python",
]

HOTKEY_PRESETS: list[str] = [
    "ctrl+alt+space",
    "ctrl+shift+space",
    "alt+space",
    "f9",
    "f8",
    "ctrl+m",
]


def normalize_vocabulary(terms: list[str]) -> list[str]:
    """공백과 중복을 제거하고 최대 1,000개까지 유지한다."""
    seen: set[str] = set()
    result: list[str] = []
    for raw in terms:
        term = raw.strip()
        if not term:
            continue
        key = term.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(term)
        if len(result) >= MAX_VOCABULARY_TERMS:
            break
    return result


def parse_vocabulary_text(text: str) -> list[str]:
    """줄바꿈 또는 쉼표로 구분된 문자열을 전문용어 목록으로 변환한다."""
    parts: list[str] = []
    for line in text.splitlines():
        for chunk in line.split(","):
            parts.append(chunk)
    return normalize_vocabulary(parts)


@dataclass
class AppConfig:
    auth_mode: str = ""  # "api_key" | "oauth" | "paid_pass" (빈 값이면 자동 마이그레이션)
    api_key_encrypted: str = ""
    pass_token_encrypted: str = ""
    pass_api_base_url: str = DEFAULT_PASS_API_BASE_URL
    pass_plan_tier: str = PlanTier.FREE_BYOK
    pass_remaining_minutes: float = 0.0
    pass_expires_at: str = ""
    oauth_client_secret_path: str = ""
    oauth_quota_project_id: str = ""
    oauth_account_email: str = ""
    trigger_mode: str = "toggle"  # "toggle" | "push_to_talk"
    hotkey: str = "ctrl+alt+space"
    transcription_mode: str = "smart"  # "smart" | "verbatim"
    language_mode: str = "auto"  # "auto" | "ko_en" | "ko"
    custom_vocabulary: list[str] = field(default_factory=lambda: list(DEFAULT_VOCABULARY))
    microphone_index: int | None = None
    sound_effects: bool = True
    trim_silence: bool = True
    restore_clipboard: bool = True
    auto_start: bool = False
    analytics_enabled: bool = True
    onboarding_completed: bool = False
    install_id: str = ""
    total_audio_seconds: float = 0.0
    daily_quota_date: str = ""
    daily_request_count: int = 0
    daily_audio_seconds: float = 0.0

    def get_api_key(self) -> str:
        return unprotect_secret(self.api_key_encrypted)

    def set_api_key(self, raw_key: str) -> None:
        self.api_key_encrypted = protect_secret(raw_key)

    def get_pass_token(self) -> str:
        return unprotect_secret(self.pass_token_encrypted)

    def set_pass_token(self, raw_token: str) -> None:
        self.pass_token_encrypted = protect_secret(raw_token)

    def effective_client_secret_path(self) -> Path | None:
        """설정된 경로가 있으면 반환, 없으면 프로젝트 기본 client_secret.json을 탐색한다."""
        raw = (self.oauth_client_secret_path or "").strip()
        if raw:
            p = Path(raw)
            if p.exists() and p.is_file():
                return p
            return None
        if DEFAULT_CLIENT_SECRET_PATH.exists() and DEFAULT_CLIENT_SECRET_PATH.is_file():
            return DEFAULT_CLIENT_SECRET_PATH
        return None

    def effective_quota_project_id(self) -> str:
        """설정된 GCP 프로젝트 ID 또는 client_secret.json의 project_id를 반환한다."""
        explicit = (self.oauth_quota_project_id or "").strip()
        if explicit:
            return explicit
        secret_path = self.effective_client_secret_path()
        if secret_path is not None:
            return extract_project_id_from_secret(secret_path)
        return ""

    def refresh_daily_quota_if_needed(self, now: datetime | None = None) -> None:
        today_key = get_quota_day_key(now)
        if self.daily_quota_date != today_key:
            self.daily_quota_date = today_key
            self.daily_request_count = 0
            self.daily_audio_seconds = 0.0

    def record_transcription_usage(
        self,
        duration_sec: float,
        now: datetime | None = None,
    ) -> None:
        sec = max(0.0, float(duration_sec))
        self.total_audio_seconds += sec
        self.refresh_daily_quota_if_needed(now)
        self.daily_request_count += 1
        self.daily_audio_seconds += sec

    def normalize(self) -> "AppConfig":
        mode = (self.auth_mode or "").strip().lower()
        if mode not in VALID_AUTH_MODES:
            mode = "api_key"
        self.auth_mode = mode
        self.oauth_client_secret_path = (self.oauth_client_secret_path or "").strip()
        self.oauth_quota_project_id = (self.oauth_quota_project_id or "").strip()
        self.oauth_account_email = (self.oauth_account_email or "").strip()
        self.pass_api_base_url = (self.pass_api_base_url or DEFAULT_PASS_API_BASE_URL).strip()
        self.pass_plan_tier = (self.pass_plan_tier or PlanTier.FREE_BYOK).strip()
        if self.pass_remaining_minutes < 0:
            self.pass_remaining_minutes = 0.0
        if not (self.install_id or "").strip():
            self.install_id = uuid.uuid4().hex
        if self.trigger_mode not in ("toggle", "push_to_talk"):
            self.trigger_mode = "toggle"
        if self.transcription_mode not in ("smart", "verbatim"):
            self.transcription_mode = "smart"
        if self.language_mode not in ("auto", "ko_en", "ko"):
            self.language_mode = "auto"
        self.hotkey = (self.hotkey or "ctrl+alt+space").strip().lower()
        self.custom_vocabulary = normalize_vocabulary(self.custom_vocabulary or [])
        if self.total_audio_seconds < 0:
            self.total_audio_seconds = 0.0
        if self.daily_request_count < 0:
            self.daily_request_count = 0
        if self.daily_audio_seconds < 0:
            self.daily_audio_seconds = 0.0
        return self


def _detect_existing_oauth(base_dir: Path, raw: dict[str, Any]) -> bool:
    if (raw.get("oauth_account_email") or "").strip():
        return True
    if (raw.get("oauth_client_secret_path") or "").strip():
        return True
    if (base_dir / "token.json").exists():
        return True
    if (base_dir / "client_secret.json").exists():
        return True
    return False


def load_config(path: Path | None = None) -> AppConfig:
    target = path or CONFIG_PATH
    base_dir = target.parent
    if not target.exists():
        has_oauth = _detect_existing_oauth(base_dir, {})
        cfg = AppConfig(
            auth_mode="oauth" if has_oauth else "api_key",
            onboarding_completed=has_oauth,
        )
        return cfg.normalize()
    try:
        raw: dict[str, Any] = json.loads(target.read_text(encoding="utf-8"))
        valid_fields = AppConfig.__dataclass_fields__.keys()
        # 구버전 config.json에 평문 api_key가 있더라도 안전하게 무시한다.
        filtered = {k: v for k, v in raw.items() if k in valid_fields}

        explicit_mode = str(filtered.get("auth_mode") or "").strip().lower()
        if explicit_mode not in VALID_AUTH_MODES:
            has_oauth = _detect_existing_oauth(base_dir, raw)
            if has_oauth:
                filtered["auth_mode"] = "oauth"
                filtered.setdefault("onboarding_completed", True)
            elif (filtered.get("api_key_encrypted") or "").strip():
                filtered["auth_mode"] = "api_key"
            else:
                filtered["auth_mode"] = "api_key"

        cfg = AppConfig(**filtered).normalize()
        cfg.refresh_daily_quota_if_needed()
        return cfg
    except Exception as exc:
        logger.warning("설정 파일 로드 실패, 기본값 사용: %s", exc)
        return AppConfig().normalize()


def save_config(config: AppConfig, path: Path | None = None) -> None:
    target = path or CONFIG_PATH
    config.normalize()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(asdict(config), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def load_history(path: Path | None = None) -> list[dict[str, Any]]:
    target = path or HISTORY_PATH
    if not target.exists():
        return []
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception as exc:
        logger.warning("기록 파일 로드 실패: %s", exc)
        return []


def append_history(
    text: str,
    duration_sec: float,
    mode: str,
    path: Path | None = None,
) -> list[dict[str, Any]]:
    target = path or HISTORY_PATH
    items = load_history(target)
    entry = {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "duration_sec": round(float(duration_sec), 2),
        "mode": mode,
        "text": text,
    }
    items.insert(0, entry)
    items = items[:MAX_HISTORY_ITEMS]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    return items


def clear_history(path: Path | None = None) -> None:
    target = path or HISTORY_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("[]", encoding="utf-8")


def set_windows_autostart(enabled: bool, script_path: Path | None = None) -> tuple[bool, str]:
    """Windows 시작 프로그램(HKCU\\...\\Run)에 등록하거나 제거한다."""
    if sys.platform != "win32":
        return False, "Windows 환경에서만 지원됩니다."

    import winreg

    target_script = script_path or AUTOSTART_SCRIPT_PATH
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            AUTOSTART_REG_KEY,
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            if enabled:
                if is_frozen():
                    command = f'"{sys.executable}"'
                else:
                    command = f'wscript.exe "{target_script}"'
                winreg.SetValueEx(key, AUTOSTART_REG_NAME, 0, winreg.REG_SZ, command)
                return True, "Windows 시작 시 자동 실행을 등록했습니다."
            try:
                winreg.DeleteValue(key, AUTOSTART_REG_NAME)
            except FileNotFoundError:
                pass
            return True, "Windows 시작 시 자동 실행을 해제했습니다."
    except Exception as exc:
        logger.warning("자동 실행 설정 실패: %s", exc)
        return False, f"자동 실행 설정 실패: {exc}"
