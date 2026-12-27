"""달빛 보이스 설정 창 (무료 API 키 / 접이식 OAuth 2.0 / 숨김 유료 패스 / 전문용어 / 기록·한도)."""

from __future__ import annotations

import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable

import pyperclip

from src.audio import list_input_devices
from src.billing.entitlement import PLAN_CATALOG, PassBillingClient, PlanTier
from src.config import (
    DEFAULT_VOCABULARY,
    HOTKEY_PRESETS,
    MAX_VOCABULARY_TERMS,
    AppConfig,
    clear_history,
    load_history,
    parse_vocabulary_text,
    save_config,
    set_windows_autostart,
)
from src.features import (
    is_free_quota_guide_enabled,
    is_oauth_advanced_ui_enabled,
    is_paid_pass_ui_enabled,
)
from src.oauth import (
    DEFAULT_CLIENT_SECRET_PATH,
    OAuthManager,
    extract_project_id_from_secret,
    validate_client_secret_file,
)
from src.providers.api_key_provider import ApiKeyProvider
from src.providers.oauth_provider import OAuthProvider
from src.providers.paid_pass_provider import PaidPassProvider
from src.quota import (
    AISTUDIO_API_KEY_URL,
    AISTUDIO_RATE_LIMIT_URL,
    FREE_TIER_NOTICE_TEXT,
    FREE_TIER_TIME_GUIDE_ROWS,
    format_free_quota_summary,
)
from src.transcriber import estimate_cost_krw

BG_DARK = "#12151E"
BG_PANEL = "#1A1F2E"
BG_INPUT = "#0F121A"
FG_TEXT = "#F3F4F6"
FG_MUTED = "#9CA3AF"
ACCENT = "#6366F1"
ACCENT_HOVER = "#4F46E5"
SUCCESS = "#10B981"
DANGER = "#EF4444"

LANGUAGE_OPTIONS = [
    ("auto", "자동 감지 (한영 혼용 추천)"),
    ("ko_en", "한국어 + 영어 고정"),
    ("ko", "한국어만"),
]


class SettingsWindow:
    """3탭 다크 모던 설정 UI (무료 BYOK 기본 · OAuth 접이식 · 유료 패스 플래그 숨김)."""

    def __init__(
        self,
        root: tk.Tk,
        get_config: Callable[[], AppConfig],
        on_save: Callable[[AppConfig], None],
        oauth: OAuthManager,
        on_hotkey_pause: Callable[[bool], None] | None = None,
        on_analytics_event: Callable[[str, dict[str, Any] | None], None] | None = None,
    ) -> None:
        self.root = root
        self._get_config = get_config
        self._on_save = on_save
        self._oauth = oauth
        self._on_hotkey_pause = on_hotkey_pause
        self._on_analytics_event = on_analytics_event
        self._win: tk.Toplevel | None = None
        self._paid_pass_section: tk.Frame | None = None
        self._device_map: dict[str, int | None] = {"시스템 기본 마이크": None}
        self._show_api_key = False
        self._oauth_expanded = False

    def _emit(self, event: str, props: dict[str, Any] | None = None) -> None:
        if self._on_analytics_event is not None:
            try:
                self._on_analytics_event(event, props)
            except Exception:
                pass

    def show(self) -> None:
        if self._win is not None and self._win.winfo_exists():
            self._update_auth_badge()
            self._update_free_quota_label()
            self._refresh_history_tab()
            self._win.deiconify()
            self._win.lift()
            self._win.focus_force()
            return

        cfg = self._get_config()
        self._paid_pass_section = None
        self._show_api_key = False
        self._oauth_expanded = cfg.auth_mode == "oauth"

        win = tk.Toplevel(self.root)
        self._win = win
        win.title("달빛 보이스 설정")
        win_w = 660
        screen_h = win.winfo_screenheight()
        screen_w = win.winfo_screenwidth()
        win_h = min(720, max(540, screen_h - 100))
        pos_x = max(0, (screen_w - win_w) // 2)
        pos_y = max(0, (screen_h - win_h) // 2 - 20)
        win.geometry(f"{win_w}x{win_h}+{pos_x}+{pos_y}")
        win.minsize(580, 520)
        win.configure(bg=BG_DARK)
        win.protocol("WM_DELETE_WINDOW", self._close)

        self._apply_ttk_theme(win)

        # 헤더 (상단 고정)
        header = tk.Frame(win, bg=BG_DARK, padx=20, pady=12)
        header.pack(side=tk.TOP, fill=tk.X)
        tk.Label(
            header, text="달빛 보이스 (Dalbit Voice)",
            bg=BG_DARK, fg=FG_TEXT, font=("Malgun Gothic", 14, "bold"),
        ).pack(side=tk.LEFT)
        mode_tag = {
            "api_key": "무료 API 키",
            "oauth": "OAuth 2.0",
            "paid_pass": "달빛 패스",
        }.get(cfg.auth_mode, "API 키")
        self._header_badge_lbl = tk.Label(
            header, text=f"gemini-transcribe-1 · {mode_tag} · GPU 0%",
            bg=BG_DARK, fg=ACCENT, font=("Malgun Gothic", 9, "bold"),
        )
        self._header_badge_lbl.pack(side=tk.RIGHT, pady=4)

        # 하단 버튼 영역 (notebook보다 먼저 pack 하여 항상 고정 노출)
        footer = tk.Frame(win, bg=BG_DARK, padx=16, pady=12)
        footer.pack(side=tk.BOTTOM, fill=tk.X)
        divider = tk.Frame(win, bg="#2D3347", height=1)
        divider.pack(side=tk.BOTTOM, fill=tk.X)

        tk.Label(
            footer,
            text="변경 후 우측 '저장 및 적용'을 눌러주세요",
            bg=BG_DARK, fg=FG_MUTED, font=("Malgun Gothic", 8),
        ).pack(side=tk.LEFT)
        tk.Button(
            footer, text="취소", command=self._close,
            bg="#262C3D", fg=FG_TEXT, activebackground="#323A52", activeforeground=FG_TEXT,
            relief=tk.FLAT, padx=18, pady=7, font=("Malgun Gothic", 9),
        ).pack(side=tk.RIGHT, padx=(8, 0))
        self._btn_save = tk.Button(
            footer, text="저장 및 적용", command=self._handle_save,
            bg=ACCENT, fg="#FFFFFF", activebackground=ACCENT_HOVER, activeforeground="#FFFFFF",
            relief=tk.FLAT, padx=22, pady=7, font=("Malgun Gothic", 9, "bold"),
        )
        self._btn_save.pack(side=tk.RIGHT)

        # 노트북 탭
        notebook = ttk.Notebook(win)
        notebook.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=16, pady=(0, 8))

        tab_basic_outer = tk.Frame(notebook, bg=BG_PANEL)
        tab_vocab = tk.Frame(notebook, bg=BG_PANEL, padx=18, pady=14)
        tab_history = tk.Frame(notebook, bg=BG_PANEL, padx=18, pady=14)

        notebook.add(tab_basic_outer, text="  기본 설정  ")
        notebook.add(tab_vocab, text="  전문용어 사전  ")
        notebook.add(tab_history, text="  최근 기록 & 비용  ")

        # 기본 설정 탭 스크롤 영역
        basic_canvas = tk.Canvas(tab_basic_outer, bg=BG_PANEL, highlightthickness=0, bd=0)
        basic_scroll = ttk.Scrollbar(
            tab_basic_outer,
            orient=tk.VERTICAL,
            command=basic_canvas.yview,
            style="Dark.Vertical.TScrollbar",
        )
        tab_basic = tk.Frame(basic_canvas, bg=BG_PANEL, padx=18, pady=14)
        basic_win_id = basic_canvas.create_window((0, 0), window=tab_basic, anchor="nw")
        basic_canvas.configure(yscrollcommand=basic_scroll.set)

        basic_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        basic_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        tab_basic.bind(
            "<Configure>",
            lambda _e: basic_canvas.configure(scrollregion=basic_canvas.bbox("all")),
        )
        basic_canvas.bind(
            "<Configure>",
            lambda e: basic_canvas.itemconfigure(basic_win_id, width=e.width),
        )

        def _on_mousewheel(event) -> None:
            try:
                if basic_canvas.winfo_exists():
                    basic_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
            except Exception:
                pass

        basic_canvas.bind("<Enter>", lambda _e: basic_canvas.bind_all("<MouseWheel>", _on_mousewheel))
        basic_canvas.bind("<Leave>", lambda _e: basic_canvas.unbind_all("<MouseWheel>"))
        win.bind("<Destroy>", lambda _e: basic_canvas.unbind_all("<MouseWheel>") if _e.widget is win else None)

        self._build_basic_tab(tab_basic, cfg)
        self._build_vocab_tab(tab_vocab, cfg)
        self._build_history_tab(tab_history, cfg)

        self._footer = footer
        win.lift()
        win.focus_force()

    def _apply_ttk_theme(self, win: tk.Toplevel) -> None:
        style = ttk.Style(win)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TNotebook", background=BG_DARK, borderwidth=0)
        style.configure(
            "TNotebook.Tab",
            background="#222738", foreground=FG_MUTED,
            padding=(12, 7), font=("Malgun Gothic", 9, "bold"),
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", BG_PANEL)],
            foreground=[("selected", FG_TEXT)],
        )
        style.configure(
            "Dark.TCombobox",
            fieldbackground=BG_INPUT,
            background="#262C3D",
            foreground=FG_TEXT,
            arrowcolor=FG_TEXT,
            bordercolor="#2D3347",
            lightcolor="#2D3347",
            darkcolor="#2D3347",
            selectbackground=BG_INPUT,
            selectforeground=FG_TEXT,
        )
        style.map(
            "Dark.TCombobox",
            fieldbackground=[("readonly", BG_INPUT), ("focus", BG_INPUT), ("disabled", "#1F2433")],
            foreground=[("readonly", FG_TEXT), ("focus", FG_TEXT), ("disabled", FG_MUTED)],
            selectbackground=[("readonly", BG_INPUT), ("focus", BG_INPUT)],
            selectforeground=[("readonly", FG_TEXT), ("focus", FG_TEXT)],
            background=[("readonly", "#262C3D"), ("active", "#323A52")],
            arrowcolor=[("readonly", FG_TEXT), ("active", "#FFFFFF")],
        )
        win.option_add("*TCombobox*Listbox.background", BG_INPUT)
        win.option_add("*TCombobox*Listbox.foreground", FG_TEXT)
        win.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        win.option_add("*TCombobox*Listbox.selectForeground", "#FFFFFF")
        win.option_add("*TCombobox*Listbox.font", ("Malgun Gothic", 9))

        style.configure(
            "Dark.Vertical.TScrollbar",
            background="#2D3347",
            troughcolor=BG_PANEL,
            bordercolor=BG_PANEL,
            arrowcolor=FG_MUTED,
            darkcolor="#2D3347",
            lightcolor="#2D3347",
        )
        style.map(
            "Dark.Vertical.TScrollbar",
            background=[("active", "#3F4863"), ("pressed", "#4F5A7A")],
            arrowcolor=[("active", FG_TEXT)],
        )

    def _label(self, parent: tk.Widget, text: str) -> tk.Label:
        return tk.Label(
            parent, text=text, bg=BG_PANEL, fg=FG_TEXT,
            font=("Malgun Gothic", 9, "bold"), anchor="w",
        )

    def _build_basic_tab(self, parent: tk.Frame, cfg: AppConfig) -> None:
        # 1. 인증 방식 선택 바
        self._auth_mode_var = tk.StringVar(value=cfg.auth_mode or "api_key")
        mode_bar = tk.Frame(parent, bg=BG_PANEL)
        mode_bar.pack(fill=tk.X, pady=(0, 6))
        tk.Label(
            mode_bar, text="인증 방식",
            bg=BG_PANEL, fg=FG_TEXT, font=("Malgun Gothic", 9, "bold"),
        ).pack(side=tk.LEFT, padx=(0, 12))
        rb_kwargs = dict(
            bg=BG_PANEL, fg=FG_TEXT, selectcolor=BG_INPUT,
            activebackground=BG_PANEL, activeforeground=FG_TEXT,
            font=("Malgun Gothic", 8, "bold"),
            command=self._on_auth_mode_radio_changed,
        )
        tk.Radiobutton(
            mode_bar, text="무료 API 키 (권장)",
            variable=self._auth_mode_var, value="api_key", **rb_kwargs,
        ).pack(side=tk.LEFT, padx=(0, 10))
        if is_paid_pass_ui_enabled():
            tk.Radiobutton(
                mode_bar, text="달빛 패스 (월정액)",
                variable=self._auth_mode_var, value="paid_pass", **rb_kwargs,
            ).pack(side=tk.LEFT, padx=(0, 10))
        if is_oauth_advanced_ui_enabled():
            tk.Radiobutton(
                mode_bar, text="고급: Google OAuth 2.0",
                variable=self._auth_mode_var, value="oauth", **rb_kwargs,
            ).pack(side=tk.LEFT)

        # 카드 A: 무료 Gemini API 키 (기본 권장)
        self._build_api_key_card(parent, cfg)

        # 카드 B: 유료 달빛 패스 (ENABLE_PAID_PASS_UI=True일 때만 생성!)
        if is_paid_pass_ui_enabled():
            self._build_paid_pass_card(parent, cfg)

        # 카드 C: 접이식 고급 설정 - Google OAuth 2.0
        if is_oauth_advanced_ui_enabled():
            self._build_oauth_accordion(parent, cfg)

        # 2. 조작 방식 (토글 / Push-to-Talk)
        self._label(parent, "녹음 조작 방식").pack(fill=tk.X, pady=(4, 4))
        self._trigger_var = tk.StringVar(value=cfg.trigger_mode)
        row_trig = tk.Frame(parent, bg=BG_PANEL)
        row_trig.pack(fill=tk.X, pady=(0, 10))
        tk.Radiobutton(
            row_trig, text="토글 (단축키 시작 → 단축키·Enter·■ 종료)",
            variable=self._trigger_var, value="toggle",
            bg=BG_PANEL, fg=FG_TEXT, selectcolor=BG_INPUT,
            activebackground=BG_PANEL, activeforeground=FG_TEXT,
            font=("Malgun Gothic", 9),
        ).pack(side=tk.LEFT, padx=(0, 14))
        tk.Radiobutton(
            row_trig, text="꾹 누르기 (Push-to-Talk)",
            variable=self._trigger_var, value="push_to_talk",
            bg=BG_PANEL, fg=FG_TEXT, selectcolor=BG_INPUT,
            activebackground=BG_PANEL, activeforeground=FG_TEXT,
            font=("Malgun Gothic", 9),
        ).pack(side=tk.LEFT)

        # 3. 단축키
        self._label(parent, "전역 단축키 (예: ctrl+alt+space, f9, ctrl+m · 고정: Enter 종료 / Esc 취소)").pack(fill=tk.X, pady=(0, 4))
        self._hotkey_var = tk.StringVar(value=cfg.hotkey)
        hotkey_box = ttk.Combobox(
            parent, textvariable=self._hotkey_var, values=HOTKEY_PRESETS,
            font=("Consolas", 10), style="Dark.TCombobox",
        )
        hotkey_box.pack(fill=tk.X, ipady=3, pady=(0, 10))

        # 4. 변환 모드 & 언어
        grid = tk.Frame(parent, bg=BG_PANEL)
        grid.pack(fill=tk.X, pady=(0, 10))
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)

        self._label(grid, "변환 모드").grid(row=0, column=0, sticky="w", pady=(0, 4))
        self._label(grid, "인식 언어").grid(row=0, column=1, sticky="w", padx=(12, 0), pady=(0, 4))

        self._mode_var = tk.StringVar(value=cfg.transcription_mode)
        mode_frame = tk.Frame(grid, bg=BG_PANEL)
        mode_frame.grid(row=1, column=0, sticky="w")
        tk.Radiobutton(
            mode_frame, text="SMART (문장 정리 추천)",
            variable=self._mode_var, value="smart",
            bg=BG_PANEL, fg=FG_TEXT, selectcolor=BG_INPUT,
            activebackground=BG_PANEL, activeforeground=FG_TEXT,
            font=("Malgun Gothic", 9),
        ).pack(anchor="w")
        tk.Radiobutton(
            mode_frame, text="VERBATIM (말한 그대로)",
            variable=self._mode_var, value="verbatim",
            bg=BG_PANEL, fg=FG_TEXT, selectcolor=BG_INPUT,
            activebackground=BG_PANEL, activeforeground=FG_TEXT,
            font=("Malgun Gothic", 9),
        ).pack(anchor="w")

        lang_labels = [lbl for _, lbl in LANGUAGE_OPTIONS]
        current_lang_lbl = next((lbl for code, lbl in LANGUAGE_OPTIONS if code == cfg.language_mode), lang_labels[0])
        self._lang_label_var = tk.StringVar(value=current_lang_lbl)
        lang_combo = ttk.Combobox(
            grid, textvariable=self._lang_label_var, values=lang_labels,
            state="readonly", font=("Malgun Gothic", 9), style="Dark.TCombobox",
        )
        lang_combo.grid(row=1, column=1, sticky="ew", padx=(12, 0), ipady=3)

        # 5. 마이크 선택
        self._label(parent, "마이크 입력 장치").pack(fill=tk.X, pady=(0, 4))
        self._device_map = {"시스템 기본 마이크": None}
        selected_label = "시스템 기본 마이크"
        for idx, name in list_input_devices():
            label = f"[{idx}] {name}"
            self._device_map[label] = idx
            if cfg.microphone_index == idx:
                selected_label = label
        self._mic_var = tk.StringVar(value=selected_label)
        mic_combo = ttk.Combobox(
            parent, textvariable=self._mic_var, values=list(self._device_map.keys()),
            state="readonly", font=("Malgun Gothic", 9), style="Dark.TCombobox",
        )
        mic_combo.pack(fill=tk.X, ipady=3, pady=(0, 10))

        # 6. 옵션 체크박스 (+ 익명 사용 통계 옵트아웃)
        opts = tk.Frame(parent, bg=BG_PANEL)
        opts.pack(fill=tk.X, pady=(2, 0))
        self._sound_var = tk.BooleanVar(value=cfg.sound_effects)
        self._trim_var = tk.BooleanVar(value=cfg.trim_silence)
        self._restore_cb_var = tk.BooleanVar(value=cfg.restore_clipboard)
        self._autostart_var = tk.BooleanVar(value=cfg.auto_start)
        self._analytics_var = tk.BooleanVar(value=cfg.analytics_enabled)

        cb_kwargs = dict(
            bg=BG_PANEL, fg=FG_TEXT, selectcolor=BG_INPUT,
            activebackground=BG_PANEL, activeforeground=FG_TEXT,
            font=("Malgun Gothic", 9),
        )
        tk.Checkbutton(opts, text="시작/완료 효과음 재생", variable=self._sound_var, **cb_kwargs).grid(row=0, column=0, sticky="w", pady=2)
        tk.Checkbutton(opts, text="무음 자동 제거·압축 (비용 절감)", variable=self._trim_var, **cb_kwargs).grid(row=0, column=1, sticky="w", padx=(18, 0), pady=2)
        tk.Checkbutton(opts, text="붙여넣기 후 기존 클립보드 복원", variable=self._restore_cb_var, **cb_kwargs).grid(row=1, column=0, sticky="w", pady=2)
        tk.Checkbutton(opts, text="Windows 시작 시 자동 실행", variable=self._autostart_var, **cb_kwargs).grid(row=1, column=1, sticky="w", padx=(18, 0), pady=2)
        tk.Checkbutton(
            opts, text="익명 사용 통계 공유 (음성·텍스트 제외)",
            variable=self._analytics_var, **cb_kwargs,
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))

    def _build_api_key_card(self, parent: tk.Frame, cfg: AppConfig) -> None:
        card = tk.Frame(
            parent, bg=BG_INPUT, padx=12, pady=10,
            highlightthickness=1, highlightbackground="#2D3347",
        )
        card.pack(fill=tk.X, pady=(0, 8))

        row_top = tk.Frame(card, bg=BG_INPUT)
        row_top.pack(fill=tk.X, pady=(0, 6))
        tk.Label(
            row_top, text="무료 Gemini API 키 (일반 사용자 권장)",
            bg=BG_INPUT, fg=FG_TEXT, font=("Malgun Gothic", 9, "bold"),
        ).pack(side=tk.LEFT)
        self._api_badge_lbl = tk.Label(
            row_top, text="", bg=BG_INPUT, fg=FG_MUTED,
            font=("Malgun Gothic", 8, "bold"),
        )
        self._api_badge_lbl.pack(side=tk.RIGHT)

        row_key = tk.Frame(card, bg=BG_INPUT)
        row_key.pack(fill=tk.X, pady=(0, 6))
        self._api_key_var = tk.StringVar(value=cfg.get_api_key())
        self._api_key_entry = tk.Entry(
            row_key, textvariable=self._api_key_var, show="•",
            bg=BG_PANEL, fg=FG_TEXT, insertbackground=FG_TEXT,
            relief=tk.FLAT, font=("Consolas", 9),
        )
        self._api_key_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=4, padx=(0, 6))
        self._btn_toggle_api_key = tk.Button(
            row_key, text="보기", command=self._toggle_api_key_visibility,
            bg="#262C3D", fg=FG_TEXT, relief=tk.FLAT, padx=8, font=("Malgun Gothic", 8),
        )
        self._btn_toggle_api_key.pack(side=tk.LEFT, ipady=2, padx=(0, 4))
        self._btn_test_api_key = tk.Button(
            row_key, text="연결 테스트", command=self._test_api_key_connection,
            bg="#262C3D", fg=FG_TEXT, relief=tk.FLAT, padx=10, font=("Malgun Gothic", 8, "bold"),
        )
        self._btn_test_api_key.pack(side=tk.LEFT, ipady=2)

        row_actions = tk.Frame(card, bg=BG_INPUT)
        row_actions.pack(fill=tk.X)
        get_key_link = tk.Label(
            row_actions, text="Google AI Studio 무료 키 받기 ↗",
            bg=BG_INPUT, fg="#818CF8", cursor="hand2",
            font=("Malgun Gothic", 8, "underline"),
        )
        get_key_link.pack(side=tk.LEFT)
        get_key_link.bind("<Button-1>", lambda _e: webbrowser.open(AISTUDIO_API_KEY_URL))

        if is_free_quota_guide_enabled():
            guide_btn = tk.Label(
                row_actions, text="무료 한도·시간 안내",
                bg=BG_INPUT, fg="#A5B4FC", cursor="hand2",
                font=("Malgun Gothic", 8, "underline"),
            )
            guide_btn.pack(side=tk.RIGHT)
            guide_btn.bind("<Button-1>", lambda _e: self._show_free_quota_modal())

        self._free_quota_lbl = tk.Label(
            card, text="", bg=BG_INPUT, fg=FG_MUTED,
            font=("Malgun Gothic", 8), anchor="w",
        )
        self._free_quota_lbl.pack(fill=tk.X, pady=(5, 0))
        self._api_status_lbl = tk.Label(
            card,
            text="API 키는 Windows 보안 저장소(DPAPI)에 암호화되어 로컬에만 보관됩니다.",
            bg=BG_INPUT, fg=FG_MUTED, font=("Malgun Gothic", 7), anchor="w",
        )
        self._api_status_lbl.pack(fill=tk.X, pady=(2, 0))
        self._update_free_quota_label()
        self._update_api_badge()

    def _build_paid_pass_card(self, parent: tk.Frame, cfg: AppConfig) -> None:
        section = tk.Frame(
            parent, bg=BG_INPUT, padx=12, pady=10,
            highlightthickness=1, highlightbackground="#4338CA",
        )
        section.pack(fill=tk.X, pady=(0, 8))
        self._paid_pass_section = section

        top = tk.Frame(section, bg=BG_INPUT)
        top.pack(fill=tk.X, pady=(0, 6))
        tk.Label(
            top, text="달빛 패스 (월정액 · API 키 불필요)",
            bg=BG_INPUT, fg=FG_TEXT, font=("Malgun Gothic", 9, "bold"),
        ).pack(side=tk.LEFT)
        plan_info = PLAN_CATALOG.get(cfg.pass_plan_tier) or PLAN_CATALOG[PlanTier.FREE_BYOK]
        self._pass_badge_lbl = tk.Label(
            top,
            text=f"{plan_info['name']} · 잔여 {cfg.pass_remaining_minutes:.0f}분",
            bg=BG_INPUT, fg="#A5B4FC", font=("Malgun Gothic", 8, "bold"),
        )
        self._pass_badge_lbl.pack(side=tk.RIGHT)

        row_lic = tk.Frame(section, bg=BG_INPUT)
        row_lic.pack(fill=tk.X, pady=(0, 6))
        self._license_key_var = tk.StringVar(value="")
        tk.Entry(
            row_lic, textvariable=self._license_key_var,
            bg=BG_PANEL, fg=FG_TEXT, insertbackground=FG_TEXT,
            relief=tk.FLAT, font=("Consolas", 9),
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=4, padx=(0, 6))
        tk.Button(
            row_lic, text="패스 활성화", command=self._activate_paid_pass,
            bg=ACCENT, fg="#FFFFFF", relief=tk.FLAT, padx=10, font=("Malgun Gothic", 8, "bold"),
        ).pack(side=tk.LEFT, ipady=2, padx=(0, 4))
        tk.Button(
            row_lic, text="연결 확인", command=self._test_paid_pass,
            bg="#262C3D", fg=FG_TEXT, relief=tk.FLAT, padx=10, font=("Malgun Gothic", 8),
        ).pack(side=tk.LEFT, ipady=2)

        row_links = tk.Frame(section, bg=BG_INPUT)
        row_links.pack(fill=tk.X)
        self._pass_status_lbl = tk.Label(
            row_links,
            text=f"만료일: {cfg.pass_expires_at or '-'}",
            bg=BG_INPUT, fg=FG_MUTED, font=("Malgun Gothic", 8),
        )
        self._pass_status_lbl.pack(side=tk.LEFT)
        portal_btn = tk.Label(
            row_links, text="요금제·구독 관리 ↗",
            bg=BG_INPUT, fg="#818CF8", cursor="hand2",
            font=("Malgun Gothic", 8, "underline"),
        )
        portal_btn.pack(side=tk.RIGHT)
        portal_btn.bind(
            "<Button-1>",
            lambda _e: webbrowser.open(
                PassBillingClient(base_url=cfg.pass_api_base_url).get_checkout_url(
                    PlanTier.PASS_STARTER, cfg.install_id
                )
            ),
        )

    def _build_oauth_accordion(self, parent: tk.Frame, cfg: AppConfig) -> None:
        wrapper = tk.Frame(
            parent, bg=BG_INPUT,
            highlightthickness=1, highlightbackground="#2D3347",
        )
        wrapper.pack(fill=tk.X, pady=(0, 10))

        self._oauth_toggle_btn = tk.Button(
            wrapper, text="", command=self._toggle_oauth_section,
            bg="#141824", fg=FG_TEXT, activebackground="#1D2233", activeforeground=FG_TEXT,
            relief=tk.FLAT, anchor="w", padx=12, pady=7,
            font=("Malgun Gothic", 8, "bold"),
        )
        self._oauth_toggle_btn.pack(fill=tk.X)

        self._oauth_body = tk.Frame(wrapper, bg=BG_INPUT, padx=12, pady=10)

        row_top = tk.Frame(self._oauth_body, bg=BG_INPUT)
        row_top.pack(fill=tk.X, pady=(0, 6))
        tk.Label(
            row_top, text="Google OAuth 2.0 인증 (GCP 프로젝트 직접 연동)",
            bg=BG_INPUT, fg=FG_TEXT, font=("Malgun Gothic", 9, "bold"),
        ).pack(side=tk.LEFT)
        self._auth_badge_lbl = tk.Label(
            row_top, text="", bg=BG_INPUT, fg=FG_MUTED,
            font=("Malgun Gothic", 8, "bold"),
        )
        self._auth_badge_lbl.pack(side=tk.RIGHT)

        row_secret_lbl = tk.Frame(self._oauth_body, bg=BG_INPUT)
        row_secret_lbl.pack(fill=tk.X, pady=(0, 3))
        tk.Label(
            row_secret_lbl, text="OAuth 클라이언트 파일 (client_secret.json)",
            bg=BG_INPUT, fg=FG_MUTED, font=("Malgun Gothic", 8),
        ).pack(side=tk.LEFT)
        guide_link = tk.Label(
            row_secret_lbl, text="1분 설정 가이드",
            bg=BG_INPUT, fg="#818CF8", cursor="hand2", font=("Malgun Gothic", 8, "underline"),
        )
        guide_link.pack(side=tk.RIGHT)
        guide_link.bind("<Button-1>", lambda _e: self._show_oauth_guide())

        row_secret = tk.Frame(self._oauth_body, bg=BG_INPUT)
        row_secret.pack(fill=tk.X, pady=(0, 6))
        initial_secret = cfg.oauth_client_secret_path
        if not initial_secret and DEFAULT_CLIENT_SECRET_PATH.exists():
            initial_secret = str(DEFAULT_CLIENT_SECRET_PATH)
        self._secret_path_var = tk.StringVar(value=initial_secret)
        tk.Entry(
            row_secret, textvariable=self._secret_path_var,
            bg=BG_PANEL, fg=FG_TEXT, insertbackground=FG_TEXT,
            relief=tk.FLAT, font=("Consolas", 9),
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=4, padx=(0, 6))
        tk.Button(
            row_secret, text="파일 선택...", command=self._browse_secret_file,
            bg="#262C3D", fg=FG_TEXT, relief=tk.FLAT, padx=10, font=("Malgun Gothic", 8),
        ).pack(side=tk.LEFT, ipady=2)

        row_proj = tk.Frame(self._oauth_body, bg=BG_INPUT)
        row_proj.pack(fill=tk.X, pady=(0, 8))
        tk.Label(
            row_proj, text="GCP 프로젝트 ID (자동 감지):",
            bg=BG_INPUT, fg=FG_MUTED, font=("Malgun Gothic", 8),
        ).pack(side=tk.LEFT, padx=(0, 8))
        self._project_id_var = tk.StringVar(value=cfg.effective_quota_project_id())
        tk.Entry(
            row_proj, textvariable=self._project_id_var,
            bg=BG_PANEL, fg=FG_TEXT, insertbackground=FG_TEXT,
            relief=tk.FLAT, font=("Consolas", 9),
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=3)

        row_btns = tk.Frame(self._oauth_body, bg=BG_INPUT)
        row_btns.pack(fill=tk.X)
        self._btn_login = tk.Button(
            row_btns, text="Google 계정으로 로그인", command=self._start_oauth_login,
            bg=ACCENT, fg="#FFFFFF", activebackground=ACCENT_HOVER, activeforeground="#FFFFFF",
            relief=tk.FLAT, padx=14, pady=5, font=("Malgun Gothic", 8, "bold"),
        )
        self._btn_login.pack(side=tk.LEFT, padx=(0, 6))
        self._btn_test = tk.Button(
            row_btns, text="연결 테스트", command=self._test_oauth_connection,
            bg="#262C3D", fg=FG_TEXT, relief=tk.FLAT, padx=12, pady=5, font=("Malgun Gothic", 8, "bold"),
        )
        self._btn_test.pack(side=tk.LEFT, padx=(0, 6))
        self._btn_logout = tk.Button(
            row_btns, text="로그아웃", command=self._handle_logout,
            bg="#3B2026", fg="#FCA5A5", relief=tk.FLAT, padx=10, pady=5, font=("Malgun Gothic", 8),
        )
        self._btn_logout.pack(side=tk.LEFT)

        self._test_status_lbl = tk.Label(
            self._oauth_body,
            text="브라우저에서 Google 계정으로 한 번만 로그인하면 token.json으로 자동 갱신됩니다.",
            bg=BG_INPUT, fg=FG_MUTED, font=("Malgun Gothic", 8), anchor="w",
        )
        self._test_status_lbl.pack(fill=tk.X, pady=(6, 0))
        self._update_auth_badge()
        self._apply_oauth_accordion_state()

    def _on_auth_mode_radio_changed(self) -> None:
        if self._auth_mode_var.get() == "oauth" and hasattr(self, "_oauth_body"):
            self._oauth_expanded = True
            self._apply_oauth_accordion_state()

    def _toggle_oauth_section(self) -> None:
        self._oauth_expanded = not self._oauth_expanded
        self._apply_oauth_accordion_state()

    def _apply_oauth_accordion_state(self) -> None:
        if not hasattr(self, "_oauth_toggle_btn") or not hasattr(self, "_oauth_body"):
            return
        if self._oauth_expanded:
            self._oauth_toggle_btn.configure(text="▾ 고급 사용자용: Google OAuth 2.0 인증 (접기)")
            self._oauth_body.pack(fill=tk.X)
        else:
            self._oauth_toggle_btn.configure(text="▸ 고급 사용자용: Google OAuth 2.0 인증 (펼치기)")
            self._oauth_body.pack_forget()

    def _build_vocab_tab(self, parent: tk.Frame, cfg: AppConfig) -> None:
        tk.Label(
            parent,
            text="자주 쓰는 프로젝트명·브랜드명·개발 용어를 줄바꿈 또는 쉼표로 입력하세요.\n음성 인식 시 해당 용어를 우선적으로 정확하게 받아씁니다 (최대 1,000개).",
            bg=BG_PANEL, fg=FG_MUTED, font=("Malgun Gothic", 9), justify="left", anchor="w",
        ).pack(fill=tk.X, pady=(0, 8))

        self._vocab_text = tk.Text(
            parent, bg=BG_INPUT, fg=FG_TEXT, insertbackground=FG_TEXT,
            relief=tk.FLAT, font=("Malgun Gothic", 10), wrap=tk.WORD, padx=10, pady=10,
        )
        self._vocab_text.pack(fill=tk.BOTH, expand=True)
        self._vocab_text.insert("1.0", "\n".join(cfg.custom_vocabulary))

        bar = tk.Frame(parent, bg=BG_PANEL)
        bar.pack(fill=tk.X, pady=(8, 0))
        self._vocab_count_lbl = tk.Label(bar, text="", bg=BG_PANEL, fg=FG_MUTED, font=("Malgun Gothic", 9))
        self._vocab_count_lbl.pack(side=tk.LEFT)
        tk.Button(
            bar, text="기본 추천 세트 복원", command=self._restore_default_vocab,
            bg="#262C3D", fg=FG_TEXT, relief=tk.FLAT, padx=12, pady=4,
            font=("Malgun Gothic", 8),
        ).pack(side=tk.RIGHT)

        self._vocab_text.bind("<KeyRelease>", lambda _e: self._update_vocab_count())
        self._update_vocab_count()

    def _build_history_tab(self, parent: tk.Frame, cfg: AppConfig) -> None:
        summary = tk.Frame(parent, bg=BG_INPUT, padx=14, pady=10)
        summary.pack(fill=tk.X, pady=(0, 10))
        summary_left = tk.Frame(summary, bg=BG_INPUT)
        summary_left.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._cost_lbl = tk.Label(
            summary_left, text="", bg=BG_INPUT, fg=FG_TEXT,
            font=("Malgun Gothic", 9, "bold"), anchor="w",
        )
        self._cost_lbl.pack(fill=tk.X)
        self._cost_sub_lbl = tk.Label(
            summary_left, text="", bg=BG_INPUT, fg=FG_MUTED,
            font=("Malgun Gothic", 8), anchor="w",
        )
        self._cost_sub_lbl.pack(fill=tk.X, pady=(2, 0))
        summary_right = tk.Frame(summary, bg=BG_INPUT)
        summary_right.pack(side=tk.RIGHT)
        self._rate_limit_btn = tk.Button(
            summary_right, text="실시간 한도 ↗",
            command=lambda: webbrowser.open(AISTUDIO_RATE_LIMIT_URL),
            bg="#262C3D", fg="#A5B4FC", relief=tk.FLAT, padx=8, pady=3,
            font=("Malgun Gothic", 8),
        )
        self._rate_limit_btn.pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(
            summary_right, text="기록 비우기", command=self._clear_history,
            bg="#3B2026", fg="#FCA5A5", relief=tk.FLAT, padx=10, pady=3,
            font=("Malgun Gothic", 8),
        ).pack(side=tk.LEFT)

        tk.Label(
            parent, text="최근 받아쓰기 (최대 20건 · 항목 클릭 시 클립보드 복사)",
            bg=BG_PANEL, fg=FG_MUTED, font=("Malgun Gothic", 8), anchor="w",
        ).pack(fill=tk.X, pady=(0, 4))

        list_frame = tk.Frame(parent, bg=BG_INPUT)
        list_frame.pack(fill=tk.BOTH, expand=True)

        scroll = tk.Scrollbar(list_frame)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)

        self._history_listbox = tk.Listbox(
            list_frame, bg=BG_INPUT, fg=FG_TEXT, selectbackground=ACCENT,
            selectforeground="#FFFFFF", relief=tk.FLAT, activestyle="none",
            font=("Malgun Gothic", 9), yscrollcommand=scroll.set,
        )
        self._history_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=6, pady=6)
        scroll.config(command=self._history_listbox.yview)

        self._history_items: list[dict] = []
        self._history_listbox.bind("<<ListboxSelect>>", self._on_history_select)
        self._copy_status_lbl = tk.Label(parent, text="", bg=BG_PANEL, fg=SUCCESS, font=("Malgun Gothic", 8), anchor="w")
        self._copy_status_lbl.pack(fill=tk.X, pady=(6, 0))

        self._refresh_history_tab(cfg)

    def _toggle_api_key_visibility(self) -> None:
        self._show_api_key = not self._show_api_key
        self._api_key_entry.configure(show="" if self._show_api_key else "•")
        self._btn_toggle_api_key.configure(text="숨김" if self._show_api_key else "보기")

    def _update_api_badge(self) -> None:
        if not hasattr(self, "_api_badge_lbl") or not self._api_badge_lbl.winfo_exists():
            return
        cfg = self._get_config()
        if cfg.get_api_key():
            self._api_badge_lbl.configure(text="🟢 API 키 저장됨", fg=SUCCESS)
        else:
            self._api_badge_lbl.configure(text="⚪ 키 입력 필요", fg=FG_MUTED)

    def _update_free_quota_label(self) -> None:
        if not hasattr(self, "_free_quota_lbl") or not self._free_quota_lbl.winfo_exists():
            return
        cfg = self._get_config()
        cfg.refresh_daily_quota_if_needed()
        self._free_quota_lbl.configure(
            text=format_free_quota_summary(cfg.daily_request_count, cfg.daily_audio_seconds)
        )

    def _test_api_key_connection(self) -> None:
        raw_key = self._api_key_var.get().strip()
        self._btn_test_api_key.configure(state=tk.DISABLED, text="확인 중...")
        self._api_status_lbl.configure(text="Google Gemini 서버(API 키)에 연결 확인 중...", fg=FG_MUTED)

        def _worker() -> None:
            ok, msg = ApiKeyProvider.test_connection(raw_key)
            self.root.after(0, lambda: self._finish_test_api_key(ok, msg))

        threading.Thread(target=_worker, daemon=True).start()

    def _finish_test_api_key(self, ok: bool, msg: str) -> None:
        if self._win is None or not self._win.winfo_exists():
            return
        self._btn_test_api_key.configure(state=tk.NORMAL, text="연결 테스트")
        self._api_status_lbl.configure(text=msg, fg=SUCCESS if ok else DANGER)
        if ok:
            self._emit("auth_connected", {"step": "settings_api_key_test"})

    def _activate_paid_pass(self) -> None:
        lic = self._license_key_var.get().strip()
        if not lic:
            self._pass_status_lbl.configure(text="라이선스 키를 입력해 주세요.", fg=DANGER)
            return
        cfg = self._get_config()
        self._pass_status_lbl.configure(text="달빛 패스 활성화 중...", fg=FG_MUTED)

        def _worker() -> None:
            try:
                client = PassBillingClient(base_url=cfg.pass_api_base_url)
                token, ent = client.activate_license(lic, cfg.install_id)
                self.root.after(0, lambda: self._finish_activate_paid_pass(True, token, ent, ""))
            except Exception as exc:
                self.root.after(0, lambda: self._finish_activate_paid_pass(False, "", None, str(exc)))

        threading.Thread(target=_worker, daemon=True).start()

    def _finish_activate_paid_pass(self, ok: bool, token: str, ent: Any, err: str) -> None:
        if self._win is None or not self._win.winfo_exists():
            return
        if not ok or ent is None:
            self._pass_status_lbl.configure(text=f"활성화 실패: {err}", fg=DANGER)
            return
        cfg = self._get_config()
        cfg.auth_mode = "paid_pass"
        cfg.set_pass_token(token)
        cfg.pass_plan_tier = ent.plan_tier
        cfg.pass_remaining_minutes = ent.remaining_minutes
        cfg.pass_expires_at = ent.expires_at
        save_config(cfg)
        self._auth_mode_var.set("paid_pass")
        self._pass_badge_lbl.configure(text=f"{ent.plan_display_name} · 잔여 {ent.remaining_minutes:.0f}분")
        self._pass_status_lbl.configure(text=f"활성화 완료 (만료일: {ent.expires_at or '-'})", fg=SUCCESS)
        self._on_save(cfg)

    def _test_paid_pass(self) -> None:
        cfg = self._get_config()
        self._pass_status_lbl.configure(text="달빛 패스 상태 확인 중...", fg=FG_MUTED)

        def _worker() -> None:
            ok, msg = PaidPassProvider.test_connection(cfg)
            self.root.after(0, lambda: self._pass_status_lbl.configure(text=msg, fg=SUCCESS if ok else DANGER) if self._win and self._win.winfo_exists() else None)

        threading.Thread(target=_worker, daemon=True).start()

    def _show_free_quota_modal(self) -> None:
        modal = tk.Toplevel(self._win)
        modal.title("Google 무료 등급(Free Tier) 한도·시간 안내")
        modal.geometry("500x340")
        modal.configure(bg=BG_PANEL)
        modal.transient(self._win)

        tk.Label(
            modal, text="gemini-transcribe-1 무료 사용 가능량 안내",
            bg=BG_PANEL, fg=FG_TEXT, font=("Malgun Gothic", 11, "bold"), anchor="w",
        ).pack(fill=tk.X, padx=18, pady=(16, 6))

        tk.Label(
            modal, text="Google AI Studio 무료 등급 기준 (카드 등록 불필요 · 일 300회 · 분당 30회 · 100K TPM)",
            bg=BG_PANEL, fg=SUCCESS, font=("Malgun Gothic", 8, "bold"), anchor="w",
        ).pack(fill=tk.X, padx=18, pady=(0, 10))

        for label, basis, duration in FREE_TIER_TIME_GUIDE_ROWS:
            row = tk.Frame(modal, bg=BG_INPUT, padx=12, pady=7)
            row.pack(fill=tk.X, padx=18, pady=2)
            tk.Label(row, text=f"{label} ({basis})", bg=BG_INPUT, fg=FG_MUTED, font=("Malgun Gothic", 9)).pack(side=tk.LEFT)
            tk.Label(row, text=duration, bg=BG_INPUT, fg=FG_TEXT, font=("Malgun Gothic", 9, "bold")).pack(side=tk.RIGHT)

        tk.Label(
            modal, text=FREE_TIER_NOTICE_TEXT,
            bg=BG_PANEL, fg=FG_MUTED, font=("Malgun Gothic", 8),
            justify="left", anchor="w", wraplength=460,
        ).pack(fill=tk.X, padx=18, pady=(12, 12))

        btns = tk.Frame(modal, bg=BG_PANEL)
        btns.pack(fill=tk.X, padx=18, pady=(0, 14))
        tk.Button(
            btns, text="내 실시간 한도 확인 ↗",
            command=lambda: webbrowser.open(AISTUDIO_RATE_LIMIT_URL),
            bg="#262C3D", fg="#A5B4FC", relief=tk.FLAT, padx=12, pady=6,
            font=("Malgun Gothic", 8, "bold"),
        ).pack(side=tk.LEFT)
        tk.Button(
            btns, text="닫기", command=modal.destroy,
            bg=ACCENT, fg="#FFFFFF", relief=tk.FLAT, padx=18, pady=6,
            font=("Malgun Gothic", 9, "bold"),
        ).pack(side=tk.RIGHT)

    def _update_auth_badge(self) -> None:
        if self._win is None or not self._win.winfo_exists():
            return
        self._update_api_badge()
        if not hasattr(self, "_auth_badge_lbl") or not self._auth_badge_lbl.winfo_exists():
            return
        cfg = self._get_config()
        if self._oauth.is_logged_in():
            email = cfg.oauth_account_email or "계정 연결됨"
            self._auth_badge_lbl.configure(text=f"🟢 로그인됨 ({email})", fg=SUCCESS)
            self._btn_logout.configure(state=tk.NORMAL)
        else:
            self._auth_badge_lbl.configure(text="⚪ 로그인 필요", fg=FG_MUTED)
            self._btn_logout.configure(state=tk.DISABLED)

    def _browse_secret_file(self) -> None:
        selected = filedialog.askopenfilename(
            parent=self._win,
            title="OAuth 클라이언트 JSON 선택 (client_secret.json)",
            filetypes=[("JSON 파일", "*.json"), ("모든 파일", "*.*")],
        )
        if not selected:
            return
        path = Path(selected)
        ok, msg = validate_client_secret_file(path)
        if not ok:
            messagebox.showwarning("파일 확인 필요", msg, parent=self._win)
            return
        self._secret_path_var.set(str(path))
        detected_proj = extract_project_id_from_secret(path)
        if detected_proj:
            self._project_id_var.set(detected_proj)
        self._test_status_lbl.configure(text="OAuth 클라이언트 파일이 선택되었습니다. 로그인 버튼을 눌러 주세요.", fg=SUCCESS)

    def _show_oauth_guide(self) -> None:
        guide = tk.Toplevel(self._win)
        guide.title("Google OAuth 2.0 1분 설정 가이드")
        guide.geometry("500x360")
        guide.configure(bg=BG_PANEL)
        guide.transient(self._win)

        tk.Label(
            guide, text="Google Cloud OAuth 2.0 설정 절차 (최초 1회)",
            bg=BG_PANEL, fg=FG_TEXT, font=("Malgun Gothic", 11, "bold"), anchor="w",
        ).pack(fill=tk.X, padx=18, pady=(16, 10))

        steps = (
            "1. Google Cloud 콘솔에서 'Generative Language API'를 사용 설정합니다.\n\n"
            "2. Google Auth Platform > Audience(대상)에서\n"
            "   사용자 유형을 '외부(External)'로 설정하고\n"
            "   테스트 사용자에 본인 Google 이메일을 추가합니다.\n\n"
            "3. Google Auth Platform > Clients(클라이언트) > '클라이언트 만들기'\n"
            "   → 애플리케이션 유형: '데스크톱 앱(Desktop app)' 선택 후 생성합니다.\n\n"
            "4. 생성된 JSON 파일을 다운로드해 달빛 보이스 설정 창에서\n"
            "   '파일 선택...'으로 지정한 뒤 'Google 계정으로 로그인'을 클릭합니다.\n\n"
            "※ '확인되지 않은 앱' 경고가 뜨면 [계속]을 눌러 진행하세요."
        )
        tk.Label(
            guide, text=steps, bg=BG_PANEL, fg=FG_TEXT,
            font=("Malgun Gothic", 9), justify="left", anchor="w",
        ).pack(fill=tk.X, padx=18, pady=(0, 14))

        links = tk.Frame(guide, bg=BG_PANEL)
        links.pack(fill=tk.X, padx=18, pady=(0, 10))
        for txt, url in [
            ("1. API 활성화 ↗", "https://console.cloud.google.com/flows/enableapi?apiid=generativelanguage.googleapis.com"),
            ("2. 테스트 사용자 ↗", "https://console.developers.google.com/auth/audience"),
            ("3. OAuth 클라이언트 ↗", "https://console.developers.google.com/auth/clients"),
        ]:
            tk.Button(
                links, text=txt, command=lambda u=url: webbrowser.open(u),
                bg="#262C3D", fg="#A5B4FC", relief=tk.FLAT, padx=10, pady=5,
                font=("Malgun Gothic", 8, "bold"),
            ).pack(side=tk.LEFT, padx=(0, 6))

        tk.Button(
            guide, text="닫기", command=guide.destroy,
            bg=ACCENT, fg="#FFFFFF", relief=tk.FLAT, padx=18, pady=6,
            font=("Malgun Gothic", 9, "bold"),
        ).pack(pady=(6, 12))

    def _start_oauth_login(self) -> None:
        raw_path = self._secret_path_var.get().strip()
        secret_path = Path(raw_path) if raw_path else DEFAULT_CLIENT_SECRET_PATH
        ok, msg = validate_client_secret_file(secret_path)
        if not ok:
            self._test_status_lbl.configure(text=msg, fg=DANGER)
            messagebox.showwarning("OAuth 파일 필요", f"{msg}\n\n우측 상단 '1분 설정 가이드'를 참고해 주세요.", parent=self._win)
            return

        self._btn_login.configure(state=tk.DISABLED, text="브라우저 로그인 대기 중...")
        self._btn_test.configure(state=tk.DISABLED)
        self._test_status_lbl.configure(text="브라우저에서 Google 계정 로그인을 완료해 주세요...", fg=FG_MUTED)

        def _worker() -> None:
            try:
                email, detected_proj = self._oauth.login(secret_path)
                self.root.after(0, lambda: self._finish_oauth_login(True, str(secret_path), email, detected_proj, ""))
            except Exception as exc:
                self.root.after(0, lambda: self._finish_oauth_login(False, str(secret_path), "", "", str(exc)))

        threading.Thread(target=_worker, daemon=True).start()

    def _finish_oauth_login(
        self,
        ok: bool,
        secret_path_str: str,
        email: str,
        detected_proj: str,
        error_msg: str,
    ) -> None:
        if self._win is None or not self._win.winfo_exists():
            return
        self._btn_login.configure(state=tk.NORMAL, text="Google 계정으로 로그인")
        self._btn_test.configure(state=tk.NORMAL)

        if not ok:
            self._test_status_lbl.configure(text=f"로그인 실패: {error_msg}", fg=DANGER)
            self._update_auth_badge()
            return

        cfg = self._get_config()
        cfg.auth_mode = "oauth"
        cfg.oauth_client_secret_path = secret_path_str
        cfg.oauth_account_email = email
        cfg.onboarding_completed = True
        if detected_proj and not self._project_id_var.get().strip():
            self._project_id_var.set(detected_proj)
        cfg.oauth_quota_project_id = self._project_id_var.get().strip() or detected_proj
        save_config(cfg)
        self._auth_mode_var.set("oauth")
        self._on_save(cfg)

        self._update_auth_badge()
        self._test_status_lbl.configure(text=f"Google 로그인 완료! ({email or '계정 연결됨'})", fg=SUCCESS)

    def _handle_logout(self) -> None:
        self._oauth.logout()
        cfg = self._get_config()
        cfg.oauth_account_email = ""
        save_config(cfg)
        self._on_save(cfg)
        self._update_auth_badge()
        self._test_status_lbl.configure(text="로그아웃되었습니다. token.json을 삭제했습니다.", fg=FG_MUTED)

    def _test_oauth_connection(self) -> None:
        proj_id = self._project_id_var.get().strip()
        if not proj_id:
            raw_path = self._secret_path_var.get().strip()
            secret_path = Path(raw_path) if raw_path else self._get_config().effective_client_secret_path()
            if secret_path is not None:
                proj_id = extract_project_id_from_secret(secret_path)
        self._btn_test.configure(state=tk.DISABLED, text="테스트 중...")
        self._test_status_lbl.configure(text="Google Gemini 서버(OAuth)에 연결 확인 중...", fg=FG_MUTED)

        def _worker() -> None:
            ok, msg = OAuthProvider.test_connection(self._oauth, proj_id)
            color = SUCCESS if ok else DANGER
            self.root.after(0, lambda: self._finish_test_oauth(msg, color))

        threading.Thread(target=_worker, daemon=True).start()

    def _finish_test_oauth(self, msg: str, color: str) -> None:
        if self._win is None or not self._win.winfo_exists():
            return
        self._btn_test.configure(state=tk.NORMAL, text="연결 테스트")
        self._test_status_lbl.configure(text=msg, fg=color)

    def _update_vocab_count(self) -> None:
        terms = parse_vocabulary_text(self._vocab_text.get("1.0", tk.END))
        self._vocab_count_lbl.configure(text=f"등록된 전문용어: {len(terms)} / {MAX_VOCABULARY_TERMS}")

    def _restore_default_vocab(self) -> None:
        self._vocab_text.delete("1.0", tk.END)
        self._vocab_text.insert("1.0", "\n".join(DEFAULT_VOCABULARY))
        self._update_vocab_count()

    def _refresh_history_tab(self, cfg: AppConfig | None = None) -> None:
        if self._win is None or not self._win.winfo_exists():
            return
        current_cfg = cfg or self._get_config()
        current_cfg.refresh_daily_quota_if_needed()
        usd, krw = estimate_cost_krw(current_cfg.total_audio_seconds)
        mins = current_cfg.total_audio_seconds / 60.0

        if current_cfg.auth_mode == "api_key":
            self._cost_lbl.configure(
                text=format_free_quota_summary(current_cfg.daily_request_count, current_cfg.daily_audio_seconds)
            )
            self._cost_sub_lbl.configure(
                text=f"누적 발화: {mins:.1f}분 (유료 전환 시 참고 비용 약 ${usd:.4f} / {krw:,}원)"
            )
            self._rate_limit_btn.pack(side=tk.LEFT, padx=(0, 6))
        elif current_cfg.auth_mode == "paid_pass":
            plan_info = PLAN_CATALOG.get(current_cfg.pass_plan_tier) or PLAN_CATALOG[PlanTier.FREE_BYOK]
            self._cost_lbl.configure(
                text=f"{plan_info['name']} · 월 잔여 {current_cfg.pass_remaining_minutes:.0f}분"
            )
            self._cost_sub_lbl.configure(
                text=f"누적 발화: {mins:.1f}분 · 만료일: {current_cfg.pass_expires_at or '-'}"
            )
            self._rate_limit_btn.pack_forget()
        else:
            self._cost_lbl.configure(
                text=f"누적 발화: {mins:.1f}분  |  예상 비용: 약 ${usd:.4f} (약 {krw:,}원)"
            )
            self._cost_sub_lbl.configure(
                text=f"오늘 호출: {current_cfg.daily_request_count}회 ({current_cfg.daily_audio_seconds / 60.0:.1f}분)"
            )
            self._rate_limit_btn.pack_forget()

        self._history_items = load_history()
        self._history_listbox.delete(0, tk.END)
        if not self._history_items:
            self._history_listbox.insert(tk.END, "아직 받아쓰기 기록이 없습니다.")
            return
        for item in self._history_items:
            ts = item.get("timestamp", "")[5:16]
            dur = item.get("duration_sec", 0.0)
            text = str(item.get("text", "")).replace("\n", " ")
            if len(text) > 58:
                text = text[:58] + "…"
            self._history_listbox.insert(tk.END, f"[{ts} · {dur:.1f}s] {text}")

    def _on_history_select(self, _event) -> None:
        sel = self._history_listbox.curselection()
        if not sel or not self._history_items:
            return
        idx = sel[0]
        if idx >= len(self._history_items):
            return
        full_text = str(self._history_items[idx].get("text", ""))
        if not full_text:
            return
        try:
            pyperclip.copy(full_text)
            self._copy_status_lbl.configure(text="선택한 문장을 클립보드에 복사했습니다!")
        except Exception as exc:
            self._copy_status_lbl.configure(text=f"복사 실패: {exc}")

    def _clear_history(self) -> None:
        clear_history()
        self._refresh_history_tab()
        self._copy_status_lbl.configure(text="최근 기록을 비웠습니다.")

    def _handle_save(self) -> None:
        cfg = self._get_config()
        prev_autostart = cfg.auto_start

        lang_label = self._lang_label_var.get()
        lang_code = next((code for code, lbl in LANGUAGE_OPTIONS if lbl == lang_label), "auto")

        secret_val = self._secret_path_var.get().strip() if hasattr(self, "_secret_path_var") else cfg.oauth_client_secret_path
        proj_val = self._project_id_var.get().strip() if hasattr(self, "_project_id_var") else cfg.oauth_quota_project_id

        new_cfg = AppConfig(
            auth_mode=self._auth_mode_var.get() or cfg.auth_mode,
            pass_token_encrypted=cfg.pass_token_encrypted,
            pass_api_base_url=cfg.pass_api_base_url,
            pass_plan_tier=cfg.pass_plan_tier,
            pass_remaining_minutes=cfg.pass_remaining_minutes,
            pass_expires_at=cfg.pass_expires_at,
            oauth_client_secret_path=secret_val,
            oauth_quota_project_id=proj_val,
            oauth_account_email=cfg.oauth_account_email,
            trigger_mode=self._trigger_var.get(),
            hotkey=self._hotkey_var.get().strip().lower() or "ctrl+alt+space",
            transcription_mode=self._mode_var.get(),
            language_mode=lang_code,
            custom_vocabulary=parse_vocabulary_text(self._vocab_text.get("1.0", tk.END)),
            microphone_index=self._device_map.get(self._mic_var.get(), None),
            sound_effects=bool(self._sound_var.get()),
            trim_silence=bool(self._trim_var.get()),
            restore_clipboard=bool(self._restore_cb_var.get()),
            auto_start=bool(self._autostart_var.get()),
            analytics_enabled=bool(self._analytics_var.get()),
            onboarding_completed=cfg.onboarding_completed or bool(self._api_key_var.get().strip()) or self._oauth.is_logged_in(),
            install_id=cfg.install_id,
            total_audio_seconds=cfg.total_audio_seconds,
            daily_quota_date=cfg.daily_quota_date,
            daily_request_count=cfg.daily_request_count,
            daily_audio_seconds=cfg.daily_audio_seconds,
        )
        new_cfg.set_api_key(self._api_key_var.get().strip())
        new_cfg.normalize()

        save_config(new_cfg)

        if new_cfg.auto_start != prev_autostart:
            ok, msg = set_windows_autostart(new_cfg.auto_start)
            if not ok:
                messagebox.showwarning("자동 실행 설정 안내", msg, parent=self._win)

        self._on_save(new_cfg)
        self._close()

    def _close(self) -> None:
        if self._win is not None and self._win.winfo_exists():
            self._win.destroy()
        self._win = None
