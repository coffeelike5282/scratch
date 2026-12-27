"""클립보드 백업/복원 및 Ctrl+V 자동 붙여넣기 모듈."""

from __future__ import annotations

import logging
import threading
import time

import pyperclip
from pynput.keyboard import Controller, Key

logger = logging.getLogger(__name__)


def paste_text(
    text: str,
    restore_clipboard: bool = True,
    pre_paste_delay: float = 0.08,
    restore_delay: float = 0.28,
) -> None:
    """텍스트를 현재 포커스된 입력창에 Ctrl+V로 붙여넣는다."""
    if not text:
        return

    previous_text: str | None = None
    if restore_clipboard:
        try:
            previous_text = pyperclip.paste()
        except Exception:
            previous_text = None

    pyperclip.copy(text)

    if pre_paste_delay > 0:
        time.sleep(pre_paste_delay)

    controller = Controller()
    # 단축키에서 눌렸던 Alt / Shift 잔상을 먼저 해제
    for mod in (Key.alt, Key.alt_l, Key.alt_r, Key.shift, Key.shift_l, Key.shift_r):
        try:
            controller.release(mod)
        except Exception:
            pass

    try:
        with controller.pressed(Key.ctrl):
            controller.press("v")
            controller.release("v")
    except Exception as exc:
        logger.warning("Ctrl+V 전송 실패: %s", exc)
        # 혹시 Ctrl이 눌린 채로 남지 않도록 안전 해제
        try:
            controller.release(Key.ctrl)
        except Exception:
            pass

    if restore_clipboard and previous_text is not None:
        def _restore() -> None:
            time.sleep(restore_delay)
            try:
                # 사용자가 그 사이에 다른 걸 복사하지 않았을 때만 복원
                if pyperclip.paste() == text:
                    pyperclip.copy(previous_text)
            except Exception:
                pass

        threading.Thread(target=_restore, daemon=True).start()
