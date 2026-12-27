"""달빛 보이스 (dalbit-voice) 실행 진입점."""

from __future__ import annotations

import ctypes
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from src.paths import get_log_path

PROJECT_DIR = Path(__file__).resolve().parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

LOG_PATH = get_log_path()
MUTEX_NAME = r"Local\DalbitVoiceSingleInstance"
ERROR_ALREADY_EXISTS = 183


def setup_logging() -> None:
    handler = RotatingFileHandler(
        LOG_PATH, maxBytes=1_000_000, backupCount=2, encoding="utf-8"
    )
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)

    if sys.stdout is not None:
        console = logging.StreamHandler(sys.stdout)
        console.setFormatter(formatter)
        root.addHandler(console)


def acquire_single_instance_mutex():
    """Windows Named Mutex로 중복 실행을 방지한다."""
    if sys.platform != "win32":
        return object()
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if not handle:
        return None
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return handle


def main() -> int:
    setup_logging()
    logger = logging.getLogger("dalbit_voice.main")

    mutex = acquire_single_instance_mutex()
    if mutex is None:
        logger.info("달빛 보이스가 이미 실행 중이므로 새 인스턴스를 종료합니다.")
        return 0

    try:
        from src.app import DalbitVoiceApp

        logger.info("달빛 보이스 시작")
        app = DalbitVoiceApp()
        app.run()
        return 0
    except Exception:
        logger.exception("치명적 오류 발생")
        return 1
    finally:
        if sys.platform == "win32" and mutex:
            try:
                ctypes.windll.kernel32.CloseHandle(mutex)
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
