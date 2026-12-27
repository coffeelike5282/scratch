"""Google OAuth 2.0 데스크톱 인증 매니저 (InstalledAppFlow + token.json 자동 갱신)."""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

import requests
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

from src.paths import get_default_client_secret_path, get_token_path

logger = logging.getLogger(__name__)

TOKEN_PATH = get_token_path()
DEFAULT_CLIENT_SECRET_PATH = get_default_client_secret_path()

OAUTH_SCOPES: list[str] = [
    "https://www.googleapis.com/auth/cloud-platform",
    "https://www.googleapis.com/auth/generative-language.retriever",
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
]

USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"


def extract_project_id_from_secret(secret_path: Path) -> str:
    """client_secret.json에서 project_id를 안전하게 추출한다."""
    try:
        data = json.loads(Path(secret_path).read_text(encoding="utf-8"))
        section = data.get("installed") or data.get("web") or {}
        return str(section.get("project_id") or "").strip()
    except Exception:
        return ""


def validate_client_secret_file(secret_path: Path) -> tuple[bool, str]:
    """OAuth 클라이언트 JSON 파일 형식을 검증한다."""
    path = Path(secret_path)
    if not path.exists() or not path.is_file():
        return False, "client_secret.json 파일을 찾을 수 없습니다."
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return False, f"JSON 파일 형식이 올바르지 않습니다: {exc}"

    if not isinstance(data, dict):
        return False, "OAuth 클라이언트 JSON 형식이 아닙니다."

    section = data.get("installed") or data.get("web")
    if not isinstance(section, dict):
        return False, "JSON에 'installed' 또는 'web' 항목이 없습니다. 데스크톱 앱 OAuth JSON인지 확인해 주세요."

    if not section.get("client_id") or not section.get("client_secret"):
        return False, "JSON에 client_id 또는 client_secret 값이 없습니다."

    return True, "확인됨"


class OAuthManager:
    """Google OAuth 2.0 토큰 로드·자동 갱신·브라우저 로그인·로그아웃 관리."""

    def __init__(self, token_path: Path = TOKEN_PATH) -> None:
        self.token_path = Path(token_path)
        self._lock = threading.Lock()
        self._creds: Credentials | None = None
        self._load_token()

    def _load_token(self) -> None:
        with self._lock:
            if not self.token_path.exists():
                self._creds = None
                return
            try:
                self._creds = Credentials.from_authorized_user_file(
                    str(self.token_path),
                    OAUTH_SCOPES,
                )
            except Exception as exc:
                logger.warning("저장된 OAuth 토큰 로드 실패: %s", exc)
                self._creds = None

    def _save_token(self, creds: Credentials) -> None:
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        self.token_path.write_text(creds.to_json(), encoding="utf-8")

    def is_logged_in(self) -> bool:
        """유효하거나 리프레시 토큰으로 갱신 가능한 자격증명이 있는지 반환한다."""
        with self._lock:
            creds = self._creds
            if creds is None:
                return False
            return bool(creds.valid or creds.refresh_token)

    def get_valid_credentials(self) -> Credentials:
        """유효한 Credentials를 반환하며, 만료 시 자동으로 갱신 후 저장한다."""
        with self._lock:
            creds = self._creds
            if creds is None:
                raise PermissionError("Google 계정 로그인이 필요합니다.")
            if creds.valid:
                return creds
            if creds.refresh_token:
                creds.refresh(Request())
                self._save_token(creds)
                return creds
            raise PermissionError("로그인 세션이 만료되었습니다. 설정에서 다시 로그인해 주세요.")

    def get_access_token(self) -> str:
        """유효한 OAuth Access Token 문자열을 반환한다."""
        creds = self.get_valid_credentials()
        token = creds.token
        if not token:
            raise PermissionError("유효한 Access Token을 가져오지 못했습니다. 다시 로그인해 주세요.")
        return token

    def _fetch_user_email(self, access_token: str) -> str:
        try:
            resp = requests.get(
                USERINFO_URL,
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=10,
            )
            if resp.status_code == 200:
                return str(resp.json().get("email") or "").strip()
        except Exception as exc:
            logger.debug("사용자 이메일 조회 실패(무시): %s", exc)
        return ""

    def login(self, client_secret_path: Path) -> tuple[str, str]:
        """브라우저 OAuth 2.0 로그인을 수행하고 (email, project_id)를 반환한다."""
        secret_path = Path(client_secret_path)
        ok, msg = validate_client_secret_file(secret_path)
        if not ok:
            raise ValueError(msg)

        from google_auth_oauthlib.flow import InstalledAppFlow

        flow = InstalledAppFlow.from_client_secrets_file(
            str(secret_path),
            OAUTH_SCOPES,
        )
        creds = flow.run_local_server(
            port=0,
            prompt="consent",
            access_type="offline",
            open_browser=True,
        )
        with self._lock:
            self._creds = creds
            self._save_token(creds)

        email = self._fetch_user_email(creds.token or "")
        project_id = extract_project_id_from_secret(secret_path)
        logger.info("Google OAuth 로그인 완료 (email=%s, project=%s)", email or "unknown", project_id or "unset")
        return email, project_id

    def logout(self) -> None:
        """메모리 자격증명을 초기화하고 token.json 파일을 삭제한다."""
        with self._lock:
            self._creds = None
            if self.token_path.exists():
                try:
                    self.token_path.unlink()
                except Exception as exc:
                    logger.warning("token.json 삭제 실패: %s", exc)
        logger.info("Google OAuth 로그아웃 완료")
