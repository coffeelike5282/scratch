"""포커스를 뺏지 않는(WS_EX_NOACTIVATE) 다크 글래스 플로팅 알약 HUD (종료 버튼 ■ 포함)."""

from __future__ import annotations

import ctypes
import logging
import sys
import tkinter as tk
from typing import Callable

logger = logging.getLogger(__name__)

# Win32 상수
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
SW_SHOWNOACTIVATE = 4
SW_HIDE = 0
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
HWND_TOPMOST = -1

TRANSPARENT_KEY = "#010203"
BG_CARD = "#151821"
BORDER_COLOR = "#2D3347"
TEXT_MAIN = "#F3F4F6"
TEXT_SUB = "#9CA3AF"
COLOR_RECORDING = "#EF4444"
COLOR_TRANSCRIBING = "#F59E0B"
COLOR_DONE = "#10B981"
COLOR_INFO = "#6366F1"
COLOR_ERROR = "#F87171"
STOP_BTN_BG = "#2A1C22"
STOP_BTN_BG_HOVER = "#4A232B"
STOP_BTN_ICON = "#FCA5A5"

HUD_WIDTH = 384
HUD_HEIGHT = 64
BAR_COUNT = 10
BAR_START_X = 186
BAR_GAP = 10


class FloatingHUD:
    """활성 창 포커스를 유지한 채 화면 하단 중앙에 상태를 표시하는 오버레이 HUD."""

    def __init__(
        self,
        root: tk.Tk,
        on_stop_click: Callable[[], None] | None = None,
    ) -> None:
        self.root = root
        self._on_stop_click = on_stop_click
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-alpha", 0.94)
        self.win.configure(bg=TRANSPARENT_KEY)
        if sys.platform == "win32":
            try:
                self.win.wm_attributes("-transparentcolor", TRANSPARENT_KEY)
            except tk.TclError:
                self.win.configure(bg=BG_CARD)

        self.canvas = tk.Canvas(
            self.win,
            width=HUD_WIDTH,
            height=HUD_HEIGHT,
            bg=TRANSPARENT_KEY,
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack()

        self._bar_levels: list[float] = [0.08] * BAR_COUNT
        self._hide_after_id: str | None = None
        self._hwnd: int | None = None
        self._mode = "hidden"

        self._build_canvas_items()
        self._place_bottom_center()
        self._apply_no_activate_style()
        self.win.withdraw()

    def _round_rect(self, x1, y1, x2, y2, r, **kwargs):
        pts = [
            x1 + r, y1,
            x2 - r, y1,
            x2, y1,
            x2, y1 + r,
            x2, y2 - r,
            x2, y2,
            x2 - r, y2,
            x1 + r, y2,
            x1, y2,
            x1, y2 - r,
            x1, y1 + r,
            x1, y1,
        ]
        return self.canvas.create_polygon(pts, smooth=True, **kwargs)

    def _build_canvas_items(self) -> None:
        self._card_bg = self._round_rect(
            2, 2, HUD_WIDTH - 2, HUD_HEIGHT - 2, 28,
            fill=BG_CARD, outline=BORDER_COLOR, width=1.5,
        )
        # 상태 점
        self._dot = self.canvas.create_oval(
            18, 25, 32, 39, fill=COLOR_INFO, outline=""
        )
        # 상태 텍스트
        self._status_text = self.canvas.create_text(
            44, 32, text="준비됨", fill=TEXT_MAIN,
            font=("Malgun Gothic", 10, "bold"), anchor="w",
        )
        # 녹음 중 고정 단축키 힌트
        self._hint_text = self.canvas.create_text(
            44, 46, text="Enter 종료 · Esc 취소", fill=TEXT_SUB,
            font=("Malgun Gothic", 8), anchor="w", state=tk.HIDDEN,
        )
        # 10막대 음량 이퀄라이저
        self._bars: list[int] = []
        cy = HUD_HEIGHT // 2
        for i in range(BAR_COUNT):
            x = BAR_START_X + i * BAR_GAP
            item = self.canvas.create_line(
                x, cy - 3, x, cy + 3,
                fill=COLOR_RECORDING, width=4, capstyle=tk.ROUND,
            )
            self._bars.append(item)

        # 시간 표시 (녹음 모드 전용)
        self._time_text = self.canvas.create_text(
            326, 32, text="00:00", fill=TEXT_SUB,
            font=("Consolas", 10, "bold"), anchor="e",
        )

        # 우측 네모난 레코드 종료 버튼 (■)
        self._stop_btn_bg = self._round_rect(
            336, 15, 370, 49, 8,
            fill=STOP_BTN_BG, outline=COLOR_RECORDING, width=1.4,
            tags=("stop_btn",),
        )
        self._stop_btn_icon = self.canvas.create_rectangle(
            347, 26, 359, 38,
            fill=STOP_BTN_ICON, outline="",
            tags=("stop_btn",),
        )
        self.canvas.tag_bind("stop_btn", "<Button-1>", self._handle_stop_click)
        self.canvas.tag_bind("stop_btn", "<Enter>", self._on_stop_hover_enter)
        self.canvas.tag_bind("stop_btn", "<Leave>", self._on_stop_hover_leave)
        self._set_stop_button_visible(False)

    def _handle_stop_click(self, _event=None) -> str:
        if self._mode == "recording" and self._on_stop_click is not None:
            self._on_stop_click()
        return "break"

    def _on_stop_hover_enter(self, _event=None) -> None:
        if self._mode != "recording":
            return
        self.canvas.itemconfigure(self._stop_btn_bg, fill=STOP_BTN_BG_HOVER)
        self.canvas.itemconfigure(self._stop_btn_icon, fill="#FFFFFF")
        self.canvas.configure(cursor="hand2")

    def _on_stop_hover_leave(self, _event=None) -> None:
        self.canvas.itemconfigure(self._stop_btn_bg, fill=STOP_BTN_BG)
        self.canvas.itemconfigure(self._stop_btn_icon, fill=STOP_BTN_ICON)
        self.canvas.configure(cursor="")

    def _set_stop_button_visible(self, visible: bool) -> None:
        state = tk.NORMAL if visible else tk.HIDDEN
        self.canvas.itemconfigure(self._stop_btn_bg, state=state)
        self.canvas.itemconfigure(self._stop_btn_icon, state=state)
        if not visible:
            self._on_stop_hover_leave()

    def _place_bottom_center(self) -> None:
        sw = self.win.winfo_screenwidth()
        sh = self.win.winfo_screenheight()
        x = (sw - HUD_WIDTH) // 2
        y = sh - HUD_HEIGHT - 74  # 작업 표시줄 위
        self.win.geometry(f"{HUD_WIDTH}x{HUD_HEIGHT}+{x}+{y}")

    def _apply_no_activate_style(self) -> None:
        if sys.platform != "win32":
            return
        try:
            self.win.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.win.winfo_id())
            if not hwnd:
                hwnd = self.win.winfo_id()
            self._hwnd = hwnd
            ex_style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            new_style = ex_style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST
            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)
        except Exception as exc:
            logger.debug("HUD NOACTIVATE 스타일 적용 실패: %s", exc)

    def _show_no_activate(self) -> None:
        if self._hide_after_id is not None:
            try:
                self.root.after_cancel(self._hide_after_id)
            except Exception:
                pass
            self._hide_after_id = None

        self._place_bottom_center()
        if sys.platform == "win32" and self._hwnd:
            try:
                self.win.deiconify()
                ctypes.windll.user32.ShowWindow(self._hwnd, SW_SHOWNOACTIVATE)
                ctypes.windll.user32.SetWindowPos(
                    self._hwnd,
                    HWND_TOPMOST,
                    0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
                )
                return
            except Exception:
                pass
        self.win.deiconify()
        self.win.lift()

    def _schedule_hide(self, delay_ms: int) -> None:
        if self._hide_after_id is not None:
            try:
                self.root.after_cancel(self._hide_after_id)
            except Exception:
                pass
        self._hide_after_id = self.root.after(delay_ms, self.hide)

    def _set_bars_visible(self, visible: bool, color: str = COLOR_RECORDING) -> None:
        state = tk.NORMAL if visible else tk.HIDDEN
        for item in self._bars:
            self.canvas.itemconfigure(item, state=state, fill=color)

    def _update_bars(self, level: float, color: str) -> None:
        clamped = max(0.06, min(1.0, float(level)))
        self._bar_levels = self._bar_levels[1:] + [clamped]
        cy = HUD_HEIGHT // 2
        for i, item in enumerate(self._bars):
            val = self._bar_levels[i]
            half_h = 3 + int(val * 14)
            x = BAR_START_X + i * BAR_GAP
            self.canvas.coords(item, x, cy - half_h, x, cy + half_h)
            self.canvas.itemconfigure(item, fill=color, state=tk.NORMAL)

    def show_recording(self, elapsed_sec: float, level: float) -> None:
        self._mode = "recording"
        mins = int(elapsed_sec) // 60
        secs = int(elapsed_sec) % 60
        self.canvas.itemconfigure(self._dot, fill=COLOR_RECORDING)
        self.canvas.coords(self._status_text, 44, 24)
        self.canvas.itemconfigure(self._status_text, text="녹음 중...", fill=TEXT_MAIN)
        self.canvas.itemconfigure(self._hint_text, state=tk.NORMAL)
        self.canvas.coords(self._time_text, 326, 32)
        self.canvas.itemconfigure(self._time_text, text=f"{mins:02d}:{secs:02d}", fill=TEXT_MAIN, state=tk.NORMAL)
        self.canvas.itemconfigure(self._card_bg, outline="#5A2229")
        self._update_bars(level, COLOR_RECORDING)
        self._set_stop_button_visible(True)
        self._show_no_activate()

    def show_transcribing(self) -> None:
        self._mode = "transcribing"
        self.canvas.itemconfigure(self._dot, fill=COLOR_TRANSCRIBING)
        self.canvas.coords(self._status_text, 44, 32)
        self.canvas.itemconfigure(self._status_text, text="변환 중...", fill=TEXT_MAIN)
        self.canvas.itemconfigure(self._hint_text, state=tk.HIDDEN)
        self.canvas.coords(self._time_text, HUD_WIDTH - 20, 32)
        self.canvas.itemconfigure(self._time_text, text="AI", fill=COLOR_TRANSCRIBING, state=tk.NORMAL)
        self.canvas.itemconfigure(self._card_bg, outline="#5C4418")
        self._set_bars_visible(False)
        self._set_stop_button_visible(False)
        self._show_no_activate()

    def _show_toast(self, dot_color: str, border_color: str, text: str, duration_ms: int = 1600) -> None:
        self._mode = "toast"
        clean = text.replace("\n", " ").strip()
        if len(clean) > 26:
            clean = clean[:26] + "…"
        self.canvas.itemconfigure(self._dot, fill=dot_color)
        self.canvas.coords(self._status_text, 44, 32)
        self.canvas.itemconfigure(self._status_text, text=clean, fill=TEXT_MAIN)
        self.canvas.itemconfigure(self._hint_text, state=tk.HIDDEN)
        self.canvas.itemconfigure(self._time_text, state=tk.HIDDEN)
        self.canvas.itemconfigure(self._card_bg, outline=border_color)
        self._set_bars_visible(False)
        self._set_stop_button_visible(False)
        self._show_no_activate()
        self._schedule_hide(duration_ms)

    def show_done(self, preview_text: str) -> None:
        self._show_toast(COLOR_DONE, "#1E4D3E", f"완료: {preview_text}", duration_ms=1500)

    def show_info(self, message: str, duration_ms: int = 1500) -> None:
        self._show_toast(COLOR_INFO, "#32365E", message, duration_ms=duration_ms)

    def show_error(self, message: str, duration_ms: int = 2600) -> None:
        self._show_toast(COLOR_ERROR, "#5A2229", message, duration_ms=duration_ms)

    def hide(self) -> None:
        self._mode = "hidden"
        self._hide_after_id = None
        self._set_stop_button_visible(False)
        if sys.platform == "win32" and self._hwnd:
            try:
                ctypes.windll.user32.ShowWindow(self._hwnd, SW_HIDE)
            except Exception:
                pass
        self.win.withdraw()

    def destroy(self) -> None:
        if self._hide_after_id is not None:
            try:
                self.root.after_cancel(self._hide_after_id)
            except Exception:
                pass
        try:
            self.win.destroy()
        except Exception:
            pass
