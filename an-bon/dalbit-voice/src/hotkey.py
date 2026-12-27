"""전역 단축키 매니저 (토글 / Push-to-Talk / Esc 취소 지원)."""

from __future__ import annotations

import logging
import threading
from typing import Callable

from pynput import keyboard

logger = logging.getLogger(__name__)

_MODIFIER_ALIASES = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "lctrl": "ctrl",
    "rctrl": "ctrl",
    "alt": "alt",
    "lalt": "alt",
    "ralt": "alt",
    "option": "alt",
    "shift": "shift",
    "lshift": "shift",
    "rshift": "shift",
    "win": "win",
    "cmd": "win",
    "super": "win",
    "meta": "win",
}


def parse_hotkey(hotkey_str: str) -> frozenset[str]:
    """'ctrl+alt+space' 같은 문자열을 정규화된 토큰 집합으로 파싱한다."""
    raw = (hotkey_str or "").strip().lower()
    if not raw:
        return frozenset({"ctrl", "alt", "space"})
    tokens: set[str] = set()
    for part in raw.split("+"):
        p = part.strip()
        if not p:
            continue
        tokens.add(_MODIFIER_ALIASES.get(p, p))
    return frozenset(tokens) if tokens else frozenset({"ctrl", "alt", "space"})


def normalize_key_token(key) -> str | None:
    """pynput 키 객체를 정규화된 토큰 문자열로 변환한다."""
    if isinstance(key, keyboard.Key):
        if key in (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
            return "ctrl"
        if key in (keyboard.Key.alt, keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt_gr):
            return "alt"
        if key in (keyboard.Key.shift, keyboard.Key.shift_l, keyboard.Key.shift_r):
            return "shift"
        if key in (keyboard.Key.cmd, keyboard.Key.cmd_l, keyboard.Key.cmd_r):
            return "win"
        if key == keyboard.Key.space:
            return "space"
        if key == keyboard.Key.esc:
            return "esc"
        name = key.name
        return name.lower() if name else None

    if isinstance(key, keyboard.KeyCode):
        # Windows에서 Ctrl/Alt와 함께 눌린 영문 키는 vk(65~90)로 판별해야 안정적이다.
        if key.vk is not None:
            if 65 <= key.vk <= 90:
                return chr(key.vk).lower()
            if 48 <= key.vk <= 57:
                return chr(key.vk)
            if 112 <= key.vk <= 123:
                return f"f{key.vk - 111}"
            if key.vk == 32:
                return "space"
            if key.vk == 27:
                return "esc"
        if key.char:
            ch = key.char.lower()
            # Ctrl 조합 시 제어 문자(\x01~\x1a)가 들어오는 경우 보정
            if len(ch) == 1 and 1 <= ord(ch) <= 26:
                return chr(ord(ch) + 96)
            return ch
    return None


class HotkeyStateTracker:
    """단위 테스트 가능한 순수 단축키 상태 전이 추적기."""

    def __init__(
        self,
        hotkey: str,
        trigger_mode: str = "toggle",
        on_toggle: Callable[[], None] | None = None,
        on_ptt_start: Callable[[], None] | None = None,
        on_ptt_stop: Callable[[], None] | None = None,
        on_cancel: Callable[[], None] | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self.combo = parse_hotkey(hotkey)
        self.trigger_mode = trigger_mode if trigger_mode in ("toggle", "push_to_talk") else "toggle"
        self.on_toggle = on_toggle
        self.on_ptt_start = on_ptt_start
        self.on_ptt_stop = on_ptt_stop
        self.on_cancel = on_cancel
        self._pressed: set[str] = set()
        self._combo_active = False

    def update(self, hotkey: str, trigger_mode: str) -> None:
        with self._lock:
            self.combo = parse_hotkey(hotkey)
            self.trigger_mode = trigger_mode if trigger_mode in ("toggle", "push_to_talk") else "toggle"
            self._combo_active = False
            self._pressed.clear()

    def handle_press(self, token: str | None) -> None:
        if not token:
            return
        callback: Callable[[], None] | None = None
        with self._lock:
            if token == "esc":
                callback = self.on_cancel
            else:
                self._pressed.add(token)
                if not self._combo_active and self.combo.issubset(self._pressed):
                    self._combo_active = True
                    if self.trigger_mode == "toggle":
                        callback = self.on_toggle
                    else:
                        callback = self.on_ptt_start
        if callback:
            callback()

    def handle_release(self, token: str | None) -> None:
        if not token:
            return
        callback: Callable[[], None] | None = None
        with self._lock:
            self._pressed.discard(token)
            if self._combo_active and not self.combo.issubset(self._pressed):
                self._combo_active = False
                if self.trigger_mode == "push_to_talk":
                    callback = self.on_ptt_stop
        if callback:
            callback()


class GlobalHotkeyManager:
    """pynput.keyboard.Listener 래퍼."""

    def __init__(
        self,
        hotkey: str,
        trigger_mode: str = "toggle",
        on_toggle: Callable[[], None] | None = None,
        on_ptt_start: Callable[[], None] | None = None,
        on_ptt_stop: Callable[[], None] | None = None,
        on_cancel: Callable[[], None] | None = None,
    ) -> None:
        self.tracker = HotkeyStateTracker(
            hotkey=hotkey,
            trigger_mode=trigger_mode,
            on_toggle=on_toggle,
            on_ptt_start=on_ptt_start,
            on_ptt_stop=on_ptt_stop,
            on_cancel=on_cancel,
        )
        self._listener: keyboard.Listener | None = None

    def start(self) -> None:
        if self._listener is not None:
            return
        self._listener = keyboard.Listener(
            on_press=lambda k: self.tracker.handle_press(normalize_key_token(k)),
            on_release=lambda k: self.tracker.handle_release(normalize_key_token(k)),
        )
        self._listener.daemon = True
        self._listener.start()
        logger.info("전역 단축키 리스너 시작: %s (%s)", "+".join(sorted(self.tracker.combo)), self.tracker.trigger_mode)

    def update(self, hotkey: str, trigger_mode: str) -> None:
        self.tracker.update(hotkey, trigger_mode)
        logger.info("전역 단축키 업데이트: %s (%s)", "+".join(sorted(self.tracker.combo)), self.tracker.trigger_mode)

    def stop(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None
