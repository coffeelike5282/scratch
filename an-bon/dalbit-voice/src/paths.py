"""소스 실행 모드와 PyInstaller 배포(.exe) 모드 간 저장 경로 자동 분기."""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DATA_FOLDER_NAME = "DalbitVoice"


def is_frozen() -> bool:
    """PyInstaller 등 번들 실행 파일로 구동 중인지 반환한다."""
    return bool(getattr(sys, "frozen", False))


def get_project_dir() -> Path:
    """실행 루트(소스 모드: dalbit-voice/, 배포 모드: exe 폴더)를 반환한다."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_app_data_dir() -> Path:
    """설정·토큰·기록·로그 저장 폴더를 반환한다.

    소스 실행 모드에서는 기존 환경(dalbit-voice/)을 그대로 사용해 무중단 호환하고,
    PyInstaller .exe 배포 모드에서는 %APPDATA%\\DalbitVoice 를 사용한다.
    """
    if not is_frozen():
        return get_project_dir()
    base = os.environ.get("APPDATA")
    target = (Path(base) if base else Path.home()) / APP_DATA_FOLDER_NAME
    target.mkdir(parents=True, exist_ok=True)
    return target


def get_config_path() -> Path:
    return get_app_data_dir() / "config.json"


def get_history_path() -> Path:
    return get_app_data_dir() / "history.json"


def get_token_path() -> Path:
    return get_app_data_dir() / "token.json"


def get_default_client_secret_path() -> Path:
    return get_app_data_dir() / "client_secret.json"


def get_log_path() -> Path:
    return get_app_data_dir() / "dalbit_voice.log"
