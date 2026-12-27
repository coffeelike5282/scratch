"""달빛 보이스 메인 앱 오케스트레이터 (상태 머신 + 3종 프로바이더 + 익명 애널리틱스 + 실패 복구)."""

from __future__ import annotations

import logging
import sys
import threading
import time
import tkinter as tk
from typing import Callable

from src.analytics import AnalyticsClient, bucket_duration
from src.audio import AudioRecorder
from src.config import AppConfig, append_history, load_config, save_config
from src.features import is_onboarding_enabled
from src.hotkey import GlobalHotkeyManager
from src.hud import FloatingHUD
from src.oauth import OAuthManager
from src.onboarding_ui import OnboardingWindow
from src.paster import paste_text
from src.settings_ui import SettingsWindow
from src.transcriber import ProviderRouter, classify_error
from src.tray import TrayController

logger = logging.getLogger(__name__)

MIN_PTT_SECONDS = 0.30


def _play_beep(freq: int, duration_ms: int, enabled: bool) -> None:
    if not enabled or sys.platform != "win32":
        return

    def _run() -> None:
        try:
            import winsound

            winsound.Beep(freq, duration_ms)
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


class DalbitVoiceApp:
    """트레이·전역 단축키·녹음·변환·HUD·온보딩·설정창을 연결하는 메인 컨트롤러."""

    def __init__(self) -> None:
        self.config: AppConfig = load_config()
        self._state_lock = threading.Lock()
        self._state: str = "idle"  # "idle" | "recording" | "transcribing"
        self._quitting = False
        self._failed_recording: tuple[bytes, float] | None = None

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("DalbitVoiceHiddenRoot")

        self.oauth = OAuthManager()
        self.router = ProviderRouter(self.oauth)
        self.analytics = AnalyticsClient(get_config=lambda: self.config)

        self.hud = FloatingHUD(self.root, on_stop_click=self.confirm_recording)
        self.settings = SettingsWindow(
            root=self.root,
            get_config=lambda: self.config,
            on_save=self.apply_config,
            oauth=self.oauth,
            on_analytics_event=self.analytics.track,
        )
        self.onboarding = OnboardingWindow(
            root=self.root,
            get_config=lambda: self.config,
            on_complete=self._on_onboarding_complete,
            on_open_settings=lambda: self.ui_call(self.settings.show),
            on_analytics_event=self.analytics.track,
        )
        self.recorder = AudioRecorder()
        self.hotkeys = GlobalHotkeyManager(
            hotkey=self.config.hotkey,
            trigger_mode=self.config.trigger_mode,
            on_toggle=self.toggle_recording,
            on_ptt_start=self.start_recording,
            on_ptt_stop=self.stop_recording_and_transcribe,
            on_cancel=self.cancel_recording,
            on_confirm=self.confirm_recording,
            is_recording_fn=lambda: self._state == "recording",
        )
        self.tray = TrayController(
            get_config=lambda: self.config,
            on_toggle_record=self.toggle_recording,
            on_set_trigger_mode=self.set_trigger_mode,
            on_set_transcription_mode=self.set_transcription_mode,
            on_open_settings=lambda: self.ui_call(self.settings.show),
            on_quit=lambda: self.ui_call(self.quit),
            has_retryable_audio=lambda: self._failed_recording is not None,
            on_retry_last=self.retry_last_recording,
            on_open_onboarding=lambda: self.ui_call(self.onboarding.show),
        )

        self._hud_timer_id: str | None = None

    def ui_call(self, fn: Callable[[], None]) -> None:
        if self._quitting:
            return
        try:
            self.root.after(0, fn)
        except Exception:
            pass

    def _set_state(self, new_state: str) -> None:
        self._state = new_state
        self.tray.set_state(new_state)

    def _on_onboarding_complete(self, new_cfg: AppConfig) -> None:
        self.config = new_cfg.normalize()
        save_config(self.config)
        self.hotkeys.update(self.config.hotkey, self.config.trigger_mode)
        self.tray.set_state(self._state)
        self.analytics.track("auth_connected", {"step": "onboarding_done"})
        self.ui_call(
            lambda: self.hud.show_info(f"준비 완료! ({self.config.hotkey.upper()})", duration_ms=2200)
        )

    def apply_config(self, new_cfg: AppConfig) -> None:
        self.config = new_cfg.normalize()
        self.hotkeys.update(self.config.hotkey, self.config.trigger_mode)
        self.tray.set_state(self._state)
        self.ui_call(lambda: self.hud.show_info(f"설정 적용됨 ({self.config.hotkey.upper()})"))
        logger.info(
            "설정 적용 완료: auth_mode=%s, hotkey=%s, trigger=%s, mode=%s, lang=%s, vocab=%d, oauth=%s, analytics=%s",
            self.config.auth_mode,
            self.config.hotkey,
            self.config.trigger_mode,
            self.config.transcription_mode,
            self.config.language_mode,
            len(self.config.custom_vocabulary),
            "logged_in" if self.oauth.is_logged_in() else "logged_out",
            "on" if self.config.analytics_enabled else "off",
        )

    def set_trigger_mode(self, mode: str) -> None:
        if mode not in ("toggle", "push_to_talk"):
            return
        self.config.trigger_mode = mode
        save_config(self.config)
        self.hotkeys.update(self.config.hotkey, self.config.trigger_mode)
        self.tray.set_state(self._state)
        label = "토글 모드" if mode == "toggle" else "꾹 누르기 모드"
        self.ui_call(lambda: self.hud.show_info(f"조작 방식: {label}"))

    def set_transcription_mode(self, mode: str) -> None:
        if mode not in ("smart", "verbatim"):
            return
        self.config.transcription_mode = mode
        save_config(self.config)
        self.tray.set_state(self._state)
        label = "SMART (문장 정리)" if mode == "smart" else "VERBATIM (그대로)"
        self.ui_call(lambda: self.hud.show_info(f"변환 모드: {label}"))

    def toggle_recording(self) -> None:
        with self._state_lock:
            state = self._state
        if state == "idle":
            self.start_recording()
        elif state == "recording":
            self.stop_recording_and_transcribe()

    def _prompt_auth_needed(self) -> None:
        if self.config.auth_mode == "api_key" and is_onboarding_enabled():
            self.ui_call(lambda: self.hud.show_error("API 키 설정 필요"))
            self.ui_call(self.onboarding.show)
            return
        if self.config.auth_mode == "oauth":
            self.ui_call(lambda: self.hud.show_error("로그인 만료됨"))
        else:
            self.ui_call(lambda: self.hud.show_error("인증 설정 필요"))
        self.ui_call(self.settings.show)

    def start_recording(self) -> None:
        with self._state_lock:
            if self._state != "idle":
                return
            if not self.router.is_ready(self.config):
                self._prompt_auth_needed()
                return
            try:
                self.recorder.start(device_index=self.config.microphone_index)
            except Exception as exc:
                logger.exception("마이크 녹음 시작 실패")
                self.ui_call(lambda: self.hud.show_error("마이크 오류 발생"))
                self.tray.notify("달빛 보이스", f"마이크를 시작할 수 없습니다: {exc}")
                return
            self._set_state("recording")

        _play_beep(880, 70, self.config.sound_effects)
        self.ui_call(self._start_hud_loop)

    def _start_hud_loop(self) -> None:
        self._stop_hud_loop()
        self._tick_hud()

    def _tick_hud(self) -> None:
        if self._quitting or self._state != "recording":
            return
        self.hud.show_recording(self.recorder.elapsed_seconds, self.recorder.current_level)
        self._hud_timer_id = self.root.after(70, self._tick_hud)

    def _stop_hud_loop(self) -> None:
        if self._hud_timer_id is not None:
            try:
                self.root.after_cancel(self._hud_timer_id)
            except Exception:
                pass
            self._hud_timer_id = None

    def cancel_recording(self) -> None:
        with self._state_lock:
            if self._state != "recording":
                return
            self.recorder.cancel()
            self._set_state("idle")

        _play_beep(340, 80, self.config.sound_effects)
        self.ui_call(self._stop_hud_loop)
        self.ui_call(lambda: self.hud.show_info("녹음 취소됨"))

    def confirm_recording(self) -> None:
        """Enter 키 또는 플로팅 HUD 종료 버튼(■) 클릭 시 즉시 변환 진행한다."""
        self.stop_recording_and_transcribe(skip_min_ptt=True)

    def retry_last_recording(self) -> None:
        """네트워크/한도 오류로 보관된 마지막 녹음을 다시 변환한다."""
        with self._state_lock:
            if self._state != "idle" or self._failed_recording is None:
                return
            payload = self._failed_recording
            self._set_state("transcribing")

        self.ui_call(self.hud.show_transcribing)
        threading.Thread(target=self._transcribe_worker, args=(payload,), daemon=True).start()

    def stop_recording_and_transcribe(self, skip_min_ptt: bool = False) -> None:
        with self._state_lock:
            if self._state != "recording":
                return
            raw_elapsed = self.recorder.elapsed_seconds
            is_ptt = self.config.trigger_mode == "push_to_talk"
            if is_ptt and not skip_min_ptt and raw_elapsed < MIN_PTT_SECONDS:
                self.recorder.cancel()
                self._set_state("idle")
                self.ui_call(self._stop_hud_loop)
                self.ui_call(self.hud.hide)
                return

            self._set_state("transcribing")

        self.ui_call(self._stop_hud_loop)
        self.ui_call(self.hud.show_transcribing)

        threading.Thread(target=self._transcribe_worker, daemon=True).start()

    def _transcribe_worker(self, retry_payload: tuple[bytes, float] | None = None) -> None:
        t0 = time.monotonic()
        is_retry = retry_payload is not None
        wav_bytes = b""
        duration_sec = 0.0
        cfg_snapshot = self.config
        try:
            if retry_payload is not None:
                wav_bytes, duration_sec = retry_payload
            else:
                wav_bytes, duration_sec, is_silent = self.recorder.stop(
                    trim_silence=cfg_snapshot.trim_silence
                )
                if is_silent or not wav_bytes:
                    self.ui_call(lambda: self.hud.show_info("감지된 음성이 없습니다"))
                    return

            result = self.router.transcribe_wav(wav_bytes, cfg_snapshot, duration_sec=duration_sec)
            text = result.text
            elapsed_api = time.monotonic() - t0
            logger.info(
                "변환 완료: provider=%s, retry=%s, audio=%.2fs, api=%.2fs, len=%d",
                result.provider_id,
                is_retry,
                duration_sec,
                elapsed_api,
                len(text),
            )

            self._failed_recording = None
            if not text:
                self.ui_call(lambda: self.hud.show_info("인식된 문장이 없습니다"))
                return

            paste_text(text, restore_clipboard=cfg_snapshot.restore_clipboard)
            self.config.record_transcription_usage(duration_sec)
            if result.remaining_minutes is not None:
                self.config.pass_remaining_minutes = max(0.0, float(result.remaining_minutes))
            save_config(self.config)
            append_history(text, duration_sec, cfg_snapshot.transcription_mode)

            self.analytics.track(
                "transcription_succeeded",
                {
                    "trigger_mode": cfg_snapshot.trigger_mode,
                    "transcription_mode": cfg_snapshot.transcription_mode,
                    "language_mode": cfg_snapshot.language_mode,
                    "duration_bucket": bucket_duration(duration_sec),
                    "duration_sec_rounded": round(duration_sec, 1),
                    "is_retry": is_retry,
                    "daily_req_count": self.config.daily_request_count,
                },
            )

            _play_beep(1174, 65, self.config.sound_effects)
            self.ui_call(lambda: self.hud.show_done(text))
        except Exception as exc:
            hud_msg, detail_msg, error_kind, retryable = classify_error(exc, cfg_snapshot.auth_mode)
            logger.warning(
                "음성 변환 실패: kind=%s, retryable=%s, auth_mode=%s, detail=%s",
                error_kind,
                retryable,
                cfg_snapshot.auth_mode,
                detail_msg,
            )
            if retryable and wav_bytes:
                self._failed_recording = (wav_bytes, duration_sec)
                self.tray.notify("달빛 보이스", detail_msg)
            elif error_kind in ("auth", "permission", "quota_402"):
                self.tray.notify("달빛 보이스", detail_msg)

            self.analytics.track(
                "transcription_failed",
                {
                    "error_kind": error_kind,
                    "duration_bucket": bucket_duration(duration_sec),
                    "is_retry": is_retry,
                    "daily_req_count": self.config.daily_request_count,
                },
            )
            _play_beep(280, 140, self.config.sound_effects)
            self.ui_call(lambda: self.hud.show_error(hud_msg))
        finally:
            with self._state_lock:
                self._set_state("idle")

    def run(self) -> None:
        self.hotkeys.start()
        self.tray.start()
        self.analytics.track(
            "app_started",
            {
                "trigger_mode": self.config.trigger_mode,
                "transcription_mode": self.config.transcription_mode,
            },
        )
        logger.info(
            "달빛 보이스 준비 완료: auth_mode=%s, hotkey=%s (%s), ready=%s",
            self.config.auth_mode,
            self.config.hotkey,
            self.config.trigger_mode,
            self.router.is_ready(self.config),
        )
        self.ui_call(
            lambda: self.hud.show_info(
                f"달빛 보이스 준비 ({self.config.hotkey.upper()})",
                duration_ms=1800,
            )
        )

        # 최초 실행 또는 미인증 시 온보딩/설정 창 자동 안내
        if not self.router.is_ready(self.config):
            if self.config.auth_mode == "api_key" and is_onboarding_enabled():
                self.root.after(400, self.onboarding.show)
            else:
                self.root.after(400, self.settings.show)

        self.root.mainloop()

    def quit(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        logger.info("달빛 보이스 종료 중...")
        self._stop_hud_loop()
        self.recorder.cancel()
        self.hotkeys.stop()
        self.tray.stop()
        self.hud.destroy()
        try:
            self.root.quit()
            self.root.destroy()
        except Exception:
            pass
