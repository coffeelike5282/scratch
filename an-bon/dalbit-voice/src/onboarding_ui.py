"""30초 무료 시작 온보딩 마법사 (무료 API 키 + 클립보드 자동 감지 + 무료 시간 환산 안내)."""

from __future__ import annotations

import threading
import tkinter as tk
import webbrowser
from typing import Any, Callable

import pyperclip

from src.billing.entitlement import DEFAULT_WEB_BASE_URL
from src.config import AppConfig
from src.features import is_paid_pass_ui_enabled
from src.providers.api_key_provider import ApiKeyProvider, validate_api_key_format
from src.quota import (
    AISTUDIO_API_KEY_URL,
    AISTUDIO_RATE_LIMIT_URL,
    FREE_TIER_NOTICE_TEXT,
    FREE_TIER_TIME_GUIDE_ROWS,
)

BG_DARK = "#12151E"
BG_PANEL = "#1A1F2E"
BG_INPUT = "#0F121A"
FG_TEXT = "#F3F4F6"
FG_MUTED = "#9CA3AF"
ACCENT = "#6366F1"
ACCENT_HOVER = "#4F46E5"
SUCCESS = "#10B981"
DANGER = "#EF4444"
BANNER_BG = "#1E2540"


class OnboardingWindow:
    """최초 실행 미인증 사용자를 위한 30초 무료 시작 마법사."""

    def __init__(
        self,
        root: tk.Tk,
        get_config: Callable[[], AppConfig],
        on_complete: Callable[[AppConfig], None],
        on_open_settings: Callable[[], None],
        on_analytics_event: Callable[[str, dict[str, Any] | None], None] | None = None,
    ) -> None:
        self.root = root
        self._get_config = get_config
        self._on_complete = on_complete
        self._on_open_settings = on_open_settings
        self._on_analytics_event = on_analytics_event
        self._win: tk.Toplevel | None = None
        self._paid_pass_banner: tk.Frame | None = None
        self._clipboard_timer_id: str | None = None
        self._last_detected_key = ""
        self._detected_key_value = ""
        self._show_key = False

    def _emit(self, event: str, props: dict[str, Any] | None = None) -> None:
        if self._on_analytics_event is not None:
            try:
                self._on_analytics_event(event, props)
            except Exception:
                pass

    def show(self) -> None:
        if self._win is not None and self._win.winfo_exists():
            self._win.deiconify()
            self._win.lift()
            self._win.focus_force()
            return

        self._paid_pass_banner = None
        win = tk.Toplevel(self.root)
        self._win = win
        win_w = 560
        screen_w = win.winfo_screenwidth()
        screen_h = win.winfo_screenheight()
        win_h = min(640, max(520, screen_h - 90))
        pos_x = max(0, (screen_w - win_w) // 2)
        pos_y = max(0, (screen_h - win_h) // 2 - 20)
        win.geometry(f"{win_w}x{win_h}+{pos_x}+{pos_y}")
        win.minsize(500, 480)
        win.title("달빛 보이스 — 30초 무료 시작")
        win.configure(bg=BG_DARK)
        win.protocol("WM_DELETE_WINDOW", self._close)

        # 하단 고정 영역
        footer = tk.Frame(win, bg=BG_DARK, padx=20, pady=12)
        footer.pack(side=tk.BOTTOM, fill=tk.X)
        tk.Frame(win, bg="#2D3347", height=1).pack(side=tk.BOTTOM, fill=tk.X)

        adv_link = tk.Label(
            footer,
            text="고급 설정 (Google OAuth 2.0 / 직접 설정)으로 이동",
            bg=BG_DARK, fg="#818CF8", cursor="hand2",
            font=("Malgun Gothic", 8, "underline"),
        )
        adv_link.pack(side=tk.LEFT)
        adv_link.bind("<Button-1>", lambda _e: self._go_to_settings())

        tk.Button(
            footer, text="나중에", command=self._close,
            bg="#262C3D", fg=FG_TEXT, relief=tk.FLAT,
            padx=14, pady=6, font=("Malgun Gothic", 9),
        ).pack(side=tk.RIGHT)

        # 스크롤 가능 본문
        canvas = tk.Canvas(win, bg=BG_DARK, highlightthickness=0, bd=0)
        body = tk.Frame(canvas, bg=BG_DARK, padx=22, pady=16)
        body_win_id = canvas.create_window((0, 0), window=body, anchor="nw")
        canvas.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        body.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(body_win_id, width=e.width))

        # 1. 헤더
        tk.Label(
            body, text="달빛 보이스에 오신 걸 환영합니다",
            bg=BG_DARK, fg=FG_TEXT, font=("Malgun Gothic", 15, "bold"), anchor="w",
        ).pack(fill=tk.X)
        tk.Label(
            body, text="GPU 0% · 로컬 모델 0MB · 내 Google 무료 API 키로 30초 만에 시작하세요",
            bg=BG_DARK, fg="#A5B4FC", font=("Malgun Gothic", 9), anchor="w",
        ).pack(fill=tk.X, pady=(4, 14))

        # 2. (숨김 조건부) 유료 달빛 패스 선택 배너
        if is_paid_pass_ui_enabled():
            banner = tk.Frame(
                body, bg=BANNER_BG, padx=14, pady=10,
                highlightthickness=1, highlightbackground="#4338CA",
            )
            banner.pack(fill=tk.X, pady=(0, 12))
            self._paid_pass_banner = banner
            tk.Label(
                banner,
                text="API 키 발급이 번거로우신가요? 달빛 패스로 바로 시작하기",
                bg=BANNER_BG, fg=FG_TEXT, font=("Malgun Gothic", 9, "bold"),
            ).pack(side=tk.LEFT)
            tk.Button(
                banner, text="패스 보기 ↗",
                command=lambda: webbrowser.open(f"{DEFAULT_WEB_BASE_URL}/pricing"),
                bg=ACCENT, fg="#FFFFFF", relief=tk.FLAT, padx=10, pady=4,
                font=("Malgun Gothic", 8, "bold"),
            ).pack(side=tk.RIGHT)

        # 3. 무료 사용 가능량 (시간 기준) 안내 카드
        quota_card = tk.Frame(
            body, bg=BG_PANEL, padx=16, pady=12,
            highlightthickness=1, highlightbackground="#2D3347",
        )
        quota_card.pack(fill=tk.X, pady=(0, 14))

        q_top = tk.Frame(quota_card, bg=BG_PANEL)
        q_top.pack(fill=tk.X, pady=(0, 6))
        tk.Label(
            q_top, text="무료로 어느 정도 쓸 수 있나요?",
            bg=BG_PANEL, fg=FG_TEXT, font=("Malgun Gothic", 10, "bold"),
        ).pack(side=tk.LEFT)
        limit_link = tk.Label(
            q_top, text="실시간 한도 확인 ↗",
            bg=BG_PANEL, fg="#818CF8", cursor="hand2",
            font=("Malgun Gothic", 8, "underline"),
        )
        limit_link.pack(side=tk.RIGHT)
        limit_link.bind("<Button-1>", lambda _e: webbrowser.open(AISTUDIO_RATE_LIMIT_URL))

        tk.Label(
            quota_card,
            text="카드 등록 불필요 · Google AI Studio 무료 등급(gemini-transcribe-1) 기준: 일 300회 · 분당 30회",
            bg=BG_PANEL, fg=SUCCESS, font=("Malgun Gothic", 8, "bold"), anchor="w",
        ).pack(fill=tk.X, pady=(0, 6))

        for label, basis, duration in FREE_TIER_TIME_GUIDE_ROWS:
            row = tk.Frame(quota_card, bg=BG_INPUT, padx=10, pady=5)
            row.pack(fill=tk.X, pady=2)
            tk.Label(
                row, text=f"{label}  ({basis})",
                bg=BG_INPUT, fg=FG_MUTED, font=("Malgun Gothic", 8), anchor="w",
            ).pack(side=tk.LEFT)
            tk.Label(
                row, text=duration,
                bg=BG_INPUT, fg=FG_TEXT, font=("Malgun Gothic", 8, "bold"), anchor="e",
            ).pack(side=tk.RIGHT)

        tk.Label(
            quota_card, text=FREE_TIER_NOTICE_TEXT,
            bg=BG_PANEL, fg=FG_MUTED, font=("Malgun Gothic", 7),
            justify="left", anchor="w", wraplength=480,
        ).pack(fill=tk.X, pady=(8, 0))

        # 4. 2단계 무료 API 키 설정 박스
        setup_card = tk.Frame(
            body, bg=BG_PANEL, padx=16, pady=14,
            highlightthickness=1, highlightbackground="#2D3347",
        )
        setup_card.pack(fill=tk.X)

        tk.Label(
            setup_card, text="1단계. Google AI Studio에서 무료 API 키 받기 (약 20초)",
            bg=BG_PANEL, fg=FG_TEXT, font=("Malgun Gothic", 9, "bold"), anchor="w",
        ).pack(fill=tk.X, pady=(0, 6))

        tk.Button(
            setup_card, text="Google AI Studio 무료 키 발급 열기 ↗",
            command=self._open_aistudio,
            bg="#262C3D", fg="#C7D2FE", activebackground="#323A52", activeforeground="#FFFFFF",
            relief=tk.FLAT, pady=8, font=("Malgun Gothic", 9, "bold"),
        ).pack(fill=tk.X, pady=(0, 12))

        tk.Label(
            setup_card, text="2단계. 발급한 API 키(AIza...) 붙여넣기",
            bg=BG_PANEL, fg=FG_TEXT, font=("Malgun Gothic", 9, "bold"), anchor="w",
        ).pack(fill=tk.X, pady=(0, 5))

        # 클립보드 자동 감지 배너 (숨김 시작)
        self._detect_banner = tk.Frame(
            setup_card, bg="#173028", padx=10, pady=6,
            highlightthickness=1, highlightbackground=SUCCESS,
        )
        tk.Label(
            self._detect_banner,
            text="클립보드에서 Gemini API 키를 감지했습니다!",
            bg="#173028", fg="#A7F3D0", font=("Malgun Gothic", 8, "bold"),
        ).pack(side=tk.LEFT)
        tk.Button(
            self._detect_banner, text="자동 입력",
            command=self._apply_detected_key,
            bg=SUCCESS, fg="#0B1410", relief=tk.FLAT, padx=10, pady=2,
            font=("Malgun Gothic", 8, "bold"),
        ).pack(side=tk.RIGHT)

        key_row = tk.Frame(setup_card, bg=BG_PANEL)
        key_row.pack(fill=tk.X, pady=(4, 10))
        self._api_key_var = tk.StringVar(value="")
        self._key_entry = tk.Entry(
            key_row, textvariable=self._api_key_var, show="•",
            bg=BG_INPUT, fg=FG_TEXT, insertbackground=FG_TEXT,
            relief=tk.FLAT, font=("Consolas", 10),
        )
        self._key_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=6, padx=(0, 6))

        self._btn_toggle_show = tk.Button(
            key_row, text="보기", command=self._toggle_show_key,
            bg="#262C3D", fg=FG_TEXT, relief=tk.FLAT, padx=10, pady=5,
            font=("Malgun Gothic", 8),
        )
        self._btn_toggle_show.pack(side=tk.LEFT, padx=(0, 4))

        tk.Button(
            key_row, text="붙여넣기", command=self._paste_from_clipboard,
            bg="#262C3D", fg=FG_TEXT, relief=tk.FLAT, padx=10, pady=5,
            font=("Malgun Gothic", 8),
        ).pack(side=tk.LEFT)

        self._btn_start = tk.Button(
            setup_card, text="연결 테스트 후 바로 시작",
            command=self._verify_and_start,
            bg=ACCENT, fg="#FFFFFF", activebackground=ACCENT_HOVER, activeforeground="#FFFFFF",
            relief=tk.FLAT, pady=9, font=("Malgun Gothic", 10, "bold"),
        )
        self._btn_start.pack(fill=tk.X, pady=(0, 6))

        self._status_lbl = tk.Label(
            setup_card,
            text="API 키는 Windows 보안 저장소(DPAPI)로 현재 PC에만 암호화 저장됩니다.",
            bg=BG_PANEL, fg=FG_MUTED, font=("Malgun Gothic", 8), anchor="w", wraplength=480,
        )
        self._status_lbl.pack(fill=tk.X)

        win.bind("<FocusIn>", lambda _e: self._check_clipboard_for_key())
        self._schedule_clipboard_check()
        self._emit("onboarding_opened", {"step": "shown"})
        win.lift()
        win.focus_force()

    def _open_aistudio(self) -> None:
        self._emit("onboarding_opened", {"step": "open_aistudio"})
        webbrowser.open(AISTUDIO_API_KEY_URL)

    def _toggle_show_key(self) -> None:
        self._show_key = not self._show_key
        self._key_entry.configure(show="" if self._show_key else "•")
        self._btn_toggle_show.configure(text="숨김" if self._show_key else "보기")

    def _paste_from_clipboard(self) -> None:
        try:
            text = (pyperclip.paste() or "").strip()
        except Exception:
            text = ""
        if not text:
            self._status_lbl.configure(text="클립보드가 비어 있습니다.", fg=DANGER)
            return
        self._api_key_var.set(text)
        self._status_lbl.configure(text="키가 입력되었습니다. '연결 테스트 후 바로 시작'을 눌러 주세요.", fg=FG_MUTED)

    def _schedule_clipboard_check(self) -> None:
        if self._win is None or not self._win.winfo_exists():
            return
        self._check_clipboard_for_key()
        self._clipboard_timer_id = self.root.after(1200, self._schedule_clipboard_check)

    def _check_clipboard_for_key(self) -> None:
        if self._win is None or not self._win.winfo_exists():
            return
        try:
            clip = (pyperclip.paste() or "").strip()
        except Exception:
            return
        if not validate_api_key_format(clip):
            return
        if clip == self._last_detected_key or clip == self._api_key_var.get().strip():
            return
        self._last_detected_key = clip
        self._detected_key_value = clip
        try:
            self._detect_banner.pack(fill=tk.X, before=self._key_entry.master, pady=(0, 6))
        except Exception:
            pass

    def _apply_detected_key(self) -> None:
        if self._detected_key_value:
            self._api_key_var.set(self._detected_key_value)
            self._detect_banner.pack_forget()
            self._status_lbl.configure(
                text="감지된 API 키를 입력했습니다. 아래 버튼을 눌러 연결을 확인해 주세요.",
                fg=SUCCESS,
            )

    def _verify_and_start(self) -> None:
        raw_key = self._api_key_var.get().strip()
        if not validate_api_key_format(raw_key):
            self._status_lbl.configure(
                text="API 키 형식을 확인해 주세요 (Google AI Studio에서 발급한 'AIza...' 키).",
                fg=DANGER,
            )
            return

        self._btn_start.configure(state=tk.DISABLED, text="연결 확인 중...")
        self._status_lbl.configure(text="Google Gemini 서버와 연결을 확인하고 있습니다...", fg=FG_MUTED)

        def _worker() -> None:
            ok, msg = ApiKeyProvider.test_connection(raw_key)
            self.root.after(0, lambda: self._finish_verify(ok, msg, raw_key))

        threading.Thread(target=_worker, daemon=True).start()

    def _finish_verify(self, ok: bool, msg: str, raw_key: str) -> None:
        if self._win is None or not self._win.winfo_exists():
            return
        self._btn_start.configure(state=tk.NORMAL, text="연결 테스트 후 바로 시작")
        if not ok:
            self._status_lbl.configure(text=msg, fg=DANGER)
            return

        cfg = self._get_config()
        cfg.auth_mode = "api_key"
        cfg.set_api_key(raw_key)
        cfg.onboarding_completed = True
        self._on_complete(cfg)
        self._close()

    def _go_to_settings(self) -> None:
        self._close()
        self._on_open_settings()

    def _close(self) -> None:
        if self._clipboard_timer_id is not None:
            try:
                self.root.after_cancel(self._clipboard_timer_id)
            except Exception:
                pass
            self._clipboard_timer_id = None
        if self._win is not None and self._win.winfo_exists():
            self._win.destroy()
        self._win = None
