"""전역 단축키 매니저 (토글 / Push-to-Talk / Esc 취소 + 트리거 키 OS 전파 차단)."""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
from typing import Callable

from pynput import keyboard

logger = logging.getLogger(__name__)

MODIFIER_TOKENS = frozenset({"ctrl", "alt", "shift", "win"})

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

# Win32 메시지 및 플래그 상수
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
LLKHF_INJECTED = 0x10
LLKHF_LOWER_IL_INJECTED = 0x02

_MODIFIER_VKS: dict[str, tuple[int, ...]] = {
    "ctrl": (0x11, 0xA2, 0xA3),
    "shift": (0x10, 0xA0, 0xA1),
    "alt": (0x12, 0xA4, 0xA5),
    "win": (0x5B, 0x5C),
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


def vk_to_token(vk_code: int) -> str | None:
    """Windows Virtual-Key 코드를 정규화된 토큰 문자열로 변환한다."""
    if vk_code in (0x11, 0xA2, 0xA3):
        return "ctrl"
    if vk_code in (0x10, 0xA0, 0xA1):
        return "shift"
    if vk_code in (0x12, 0xA4, 0xA5):
        return "alt"
    if vk_code in (0x5B, 0x5C):
        return "win"
    if vk_code == 0x20:
        return "space"
    if vk_code == 0x1B:
        return "esc"
    if vk_code == 0x0D:
        return "enter"
    if 0x41 <= vk_code <= 0x5A:
        return chr(vk_code).lower()
    if 0x30 <= vk_code <= 0x39:
        return chr(vk_code)
    if 0x70 <= vk_code <= 0x7B:
        return f"f{vk_code - 0x6F}"
    return None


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
        if key == keyboard.Key.enter:
            return "enter"
        name = key.name
        return name.lower() if name else None

    if isinstance(key, keyboard.KeyCode):
        if key.vk is not None:
            mapped = vk_to_token(int(key.vk))
            if mapped is not None:
                return mapped
        if key.char:
            ch = key.char.lower()
            if len(ch) == 1 and 1 <= ord(ch) <= 26:
                return chr(ord(ch) + 96)
            return ch
    return None


class HotkeyStateTracker:
    """단위 테스트 가능한 순수 단축키 상태 전이 및 억제(suppress) 판정기."""

    def __init__(
        self,
        hotkey: str,
        trigger_mode: str = "toggle",
        on_toggle: Callable[[], None] | None = None,
        on_ptt_start: Callable[[], None] | None = None,
        on_ptt_stop: Callable[[], None] | None = None,
        on_cancel: Callable[[], None] | None = None,
        on_confirm: Callable[[], None] | None = None,
        is_recording_fn: Callable[[], bool] | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self.combo = parse_hotkey(hotkey)
        self.trigger_mode = trigger_mode if trigger_mode in ("toggle", "push_to_talk") else "toggle"
        self.on_toggle = on_toggle
        self.on_ptt_start = on_ptt_start
        self.on_ptt_stop = on_ptt_stop
        self.on_cancel = on_cancel
        self.on_confirm = on_confirm
        self.is_recording_fn = is_recording_fn
        self._pressed: set[str] = set()
        self._suppressed_tokens: set[str] = set()
        self._combo_active = False

    def update(self, hotkey: str, trigger_mode: str) -> None:
        with self._lock:
            self.combo = parse_hotkey(hotkey)
            self.trigger_mode = trigger_mode if trigger_mode in ("toggle", "push_to_talk") else "toggle"
            self._combo_active = False
            self._pressed.clear()
            self._suppressed_tokens.clear()

    def sync_modifiers(self, active_modifiers: set[str], exclude_token: str | None = None) -> None:
        """OS 실제 Modifier 상태와 동기화해 놓친 keyup으로 인한 오탐을 방지한다."""
        with self._lock:
            for mod in MODIFIER_TOKENS:
                if mod == exclude_token:
                    continue
                if mod not in active_modifiers:
                    self._pressed.discard(mod)
            if self._combo_active and not self.combo.issubset(self._pressed):
                self._combo_active = False

    def _invoke(self, callback: Callable[[], None] | None, dispatch_async: bool) -> None:
        if callback is None:
            return
        if dispatch_async:
            threading.Thread(target=callback, daemon=True).start()
        else:
            callback()

    def handle_press(self, token: str | None, dispatch_async: bool = False) -> bool:
        """키 press 처리. OS 전파를 차단해야 하면 True를 반환한다."""
        if not token:
            return False

        callback: Callable[[], None] | None = None
        should_suppress = False

        if token == "esc":
            is_rec = True if self.is_recording_fn is None else bool(self.is_recording_fn())
            if is_rec:
                with self._lock:
                    self._suppressed_tokens.add("esc")
                callback = self.on_cancel
                should_suppress = True
            self._invoke(callback, dispatch_async)
            return should_suppress

        if token == "enter":
            is_rec = (self.on_confirm is not None) if self.is_recording_fn is None else bool(self.is_recording_fn())
            if is_rec:
                with self._lock:
                    self._suppressed_tokens.add("enter")
                callback = self.on_confirm
                should_suppress = True
            self._invoke(callback, dispatch_async)
            return should_suppress

        with self._lock:
            self._pressed.add(token)
            if self.combo.issubset(self._pressed):
                if not self._combo_active:
                    self._combo_active = True
                    if self.trigger_mode == "toggle":
                        callback = self.on_toggle
                    else:
                        callback = self.on_ptt_start
                # 비-Modifier 트리거 키(space, f9, m 등)는 OS 전파 차단 (키 반복 포함)
                if token not in MODIFIER_TOKENS and token in self.combo:
                    self._suppressed_tokens.add(token)
                    should_suppress = True

        self._invoke(callback, dispatch_async)
        return should_suppress

    def handle_release(self, token: str | None, dispatch_async: bool = False) -> bool:
        """키 release 처리. 눌릴 때 차단된 키면 keyup도 차단(True)한다."""
        if not token:
            return False

        callback: Callable[[], None] | None = None
        should_suppress = False

        with self._lock:
            self._pressed.discard(token)
            if self._combo_active and not self.combo.issubset(self._pressed):
                self._combo_active = False
                if self.trigger_mode == "push_to_talk":
                    callback = self.on_ptt_stop
            if token in self._suppressed_tokens:
                self._suppressed_tokens.discard(token)
                should_suppress = True

        self._invoke(callback, dispatch_async)
        return should_suppress


def _get_os_active_modifiers() -> set[str]:
    active: set[str] = set()
    if sys.platform != "win32":
        return active
    try:
        user32 = ctypes.windll.user32
        for mod, vks in _MODIFIER_VKS.items():
            if any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in vks):
                active.add(mod)
    except Exception:
        pass
    return active


class GlobalHotkeyManager:
    """pynput.keyboard.Listener 래퍼 (Windows에서는 win32_event_filter로 트리거 키 차단)."""

    def __init__(
        self,
        hotkey: str,
        trigger_mode: str = "toggle",
        on_toggle: Callable[[], None] | None = None,
        on_ptt_start: Callable[[], None] | None = None,
        on_ptt_stop: Callable[[], None] | None = None,
        on_cancel: Callable[[], None] | None = None,
        on_confirm: Callable[[], None] | None = None,
        is_recording_fn: Callable[[], bool] | None = None,
    ) -> None:
        self.tracker = HotkeyStateTracker(
            hotkey=hotkey,
            trigger_mode=trigger_mode,
            on_toggle=on_toggle,
            on_ptt_start=on_ptt_start,
            on_ptt_stop=on_ptt_stop,
            on_cancel=on_cancel,
            on_confirm=on_confirm,
            is_recording_fn=is_recording_fn,
        )
        self._listener: keyboard.Listener | None = None

    def _win32_event_filter(self, msg: int, data) -> bool:
        # 프로그램이 주입한 가상 키(paster.py의 Ctrl+V 등)는 그대로 통과
        if int(data.flags) & (LLKHF_INJECTED | LLKHF_LOWER_IL_INJECTED):
            return True

        token = vk_to_token(int(data.vkCode))
        if token is None:
            return True

        if msg in (WM_KEYDOWN, WM_SYSKEYDOWN):
            if token not in MODIFIER_TOKENS:
                self.tracker.sync_modifiers(_get_os_active_modifiers(), exclude_token=token)
            if self.tracker.handle_press(token, dispatch_async=True):
                if self._listener is not None:
                    self._listener.suppress_event()
        elif msg in (WM_KEYUP, WM_SYSKEYUP):
            if self.tracker.handle_release(token, dispatch_async=True):
                if self._listener is not None:
                    self._listener.suppress_event()

        return True

    def start(self) -> None:
        if self._listener is not None:
            return
        if sys.platform == "win32":
            self._listener = keyboard.Listener(win32_event_filter=self._win32_event_filter)
        else:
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
