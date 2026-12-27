"""시스템 트레이 아이콘 및 우클릭 메뉴 (pystray + Pillow 동적 생성)."""

from __future__ import annotations

import logging
import threading
from typing import Callable

from PIL import Image, ImageDraw
import pystray

from src import APP_NAME
from src.config import AppConfig

logger = logging.getLogger(__name__)

STATE_COLORS = {
    "idle": "#6366F1",         # 달빛 인디고
    "recording": "#EF4444",    # 녹음 빨강
    "transcribing": "#F59E0B", # 변환 앰버
}


def create_tray_icon(state: str = "idle", size: int = 64) -> Image.Image:
    """외부 .ico 파일 없이 상태별 원형 마이크 아이콘을 생성한다."""
    color = STATE_COLORS.get(state, STATE_COLORS["idle"])
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 원형 배경
    draw.ellipse((4, 4, size - 4, size - 4), fill=color)
    # 마이크 캡슐
    draw.rounded_rectangle((23, 14, 41, 37), radius=9, fill="#FFFFFF")
    # 마이크 스탠드 호
    draw.arc((16, 20, 48, 46), start=0, end=180, fill="#FFFFFF", width=4)
    # 마이크 기둥 & 받침
    draw.line((32, 45, 32, 52), fill="#FFFFFF", width=4)
    draw.line((23, 52, 41, 52), fill="#FFFFFF", width=4)
    return img


class TrayController:
    """Windows 시스템 트레이 아이콘 컨트롤러."""

    def __init__(
        self,
        get_config: Callable[[], AppConfig],
        on_toggle_record: Callable[[], None],
        on_set_trigger_mode: Callable[[str], None],
        on_set_transcription_mode: Callable[[str], None],
        on_open_settings: Callable[[], None],
        on_quit: Callable[[], None],
    ) -> None:
        self._get_config = get_config
        self._on_toggle_record = on_toggle_record
        self._on_set_trigger_mode = on_set_trigger_mode
        self._on_set_transcription_mode = on_set_transcription_mode
        self._on_open_settings = on_open_settings
        self._on_quit = on_quit
        self._icon: pystray.Icon | None = None
        self._icons_cache = {s: create_tray_icon(s) for s in STATE_COLORS}
        self._state = "idle"

    def _build_menu(self) -> pystray.Menu:
        return pystray.Menu(
            pystray.MenuItem(
                "🎙 녹음 시작 / 중지",
                lambda _i, _m: self._on_toggle_record(),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "조작: 토글 모드",
                lambda _i, _m: self._on_set_trigger_mode("toggle"),
                checked=lambda _m: self._get_config().trigger_mode == "toggle",
                radio=True,
            ),
            pystray.MenuItem(
                "조작: 꾹 누르기 (Push-to-Talk)",
                lambda _i, _m: self._on_set_trigger_mode("push_to_talk"),
                checked=lambda _m: self._get_config().trigger_mode == "push_to_talk",
                radio=True,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "변환: SMART (문장 정리)",
                lambda _i, _m: self._on_set_transcription_mode("smart"),
                checked=lambda _m: self._get_config().transcription_mode == "smart",
                radio=True,
            ),
            pystray.MenuItem(
                "변환: VERBATIM (그대로)",
                lambda _i, _m: self._on_set_transcription_mode("verbatim"),
                checked=lambda _m: self._get_config().transcription_mode == "verbatim",
                radio=True,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "⚙ 설정 열기",
                lambda _i, _m: self._on_open_settings(),
                default=True,
            ),
            pystray.MenuItem(
                "❌ 종료",
                lambda _i, _m: self._on_quit(),
            ),
        )

    def start(self) -> None:
        if self._icon is not None:
            return
        self._icon = pystray.Icon(
            "dalbit_voice",
            icon=self._icons_cache["idle"],
            title=self._make_tooltip("idle"),
            menu=self._build_menu(),
        )
        threading.Thread(target=self._icon.run, daemon=True).start()
        logger.info("시스템 트레이 아이콘 시작 완료")

    def _make_tooltip(self, state: str) -> str:
        cfg = self._get_config()
        status_txt = {
            "idle": "대기 중",
            "recording": "녹음 중...",
            "transcribing": "변환 중...",
        }.get(state, "대기 중")
        return f"{APP_NAME} · {status_txt} ({cfg.hotkey.upper()})"

    def set_state(self, state: str) -> None:
        self._state = state
        if self._icon is None:
            return
        try:
            self._icon.icon = self._icons_cache.get(state, self._icons_cache["idle"])
            self._icon.title = self._make_tooltip(state)
            self._icon.update_menu()
        except Exception as exc:
            logger.debug("트레이 상태 업데이트 실패: %s", exc)

    def stop(self) -> None:
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                pass
            self._icon = None
