"""달빛 보이스 코어 모듈 단위 테스트."""

from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from src.audio import SAMPLE_RATE, encode_wav_bytes, trim_silence_samples
from src.config import (
    MAX_VOCABULARY_TERMS,
    AppConfig,
    append_history,
    clear_history,
    load_config,
    load_history,
    normalize_vocabulary,
    parse_vocabulary_text,
    save_config,
)
from src.hotkey import HotkeyStateTracker, parse_hotkey
from src.transcriber import build_transcription_config, estimate_cost_krw


def _make_tone(seconds: float, amplitude: int = 3000, sr: int = SAMPLE_RATE) -> np.ndarray:
    t = np.linspace(0, seconds, int(sr * seconds), endpoint=False)
    return (np.sin(2 * np.pi * 440 * t) * amplitude).astype(np.int16)


def _make_silence(seconds: float, sr: int = SAMPLE_RATE) -> np.ndarray:
    return np.zeros(int(sr * seconds), dtype=np.int16)


class TestConfig(unittest.TestCase):
    def test_save_load_and_env_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg = AppConfig(
                api_key="",
                trigger_mode="push_to_talk",
                hotkey="Ctrl+Shift+Space",
                transcription_mode="verbatim",
                language_mode="ko_en",
                custom_vocabulary=["달빛마루", "달빛마루", "  Gemini  ", ""],
                total_audio_seconds=120.5,
            )
            save_config(cfg, cfg_path)
            loaded = load_config(cfg_path)
            self.assertEqual(loaded.trigger_mode, "push_to_talk")
            self.assertEqual(loaded.hotkey, "ctrl+shift+space")
            self.assertEqual(loaded.transcription_mode, "verbatim")
            self.assertEqual(loaded.language_mode, "ko_en")
            self.assertEqual(loaded.custom_vocabulary, ["달빛마루", "Gemini"])
            self.assertAlmostEqual(loaded.total_audio_seconds, 120.5)

            with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "env-test-key"}, clear=False):
                self.assertEqual(loaded.effective_api_key(), "env-test-key")

    def test_history_limit_20_and_clear(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            hist_path = Path(tmp) / "history.json"
            for i in range(25):
                append_history(f"테스트 문장 {i}", 1.5, "smart", hist_path)
            items = load_history(hist_path)
            self.assertEqual(len(items), 20)
            self.assertEqual(items[0]["text"], "테스트 문장 24")
            clear_history(hist_path)
            self.assertEqual(load_history(hist_path), [])

    def test_vocabulary_cap_1000(self) -> None:
        raw = [f"term-{i}" for i in range(1200)]
        normalized = normalize_vocabulary(raw)
        self.assertEqual(len(normalized), MAX_VOCABULARY_TERMS)
        parsed = parse_vocabulary_text("달빛, 스레드\nThreads, 달빛\nAntigravity")
        self.assertEqual(parsed, ["달빛", "스레드", "Threads", "Antigravity"])


class TestAudio(unittest.TestCase):
    def test_pure_silence_detected(self) -> None:
        samples = _make_silence(2.0)
        out, is_silent = trim_silence_samples(samples, SAMPLE_RATE)
        self.assertTrue(is_silent)
        self.assertEqual(out.size, 0)

    def test_leading_trailing_trim_and_long_pause_compress(self) -> None:
        # 1.0초 무음 + 0.5초 발화 + 2.0초 긴 침묵 + 0.5초 발화 + 1.0초 무음 = 5.0초
        samples = np.concatenate([
            _make_silence(1.0),
            _make_tone(0.5, 3500),
            _make_silence(2.0),
            _make_tone(0.5, 3500),
            _make_silence(1.0),
        ])
        out, is_silent = trim_silence_samples(samples, SAMPLE_RATE)
        self.assertFalse(is_silent)
        out_sec = out.size / SAMPLE_RATE
        # 앞뒤 패딩(~0.36s) + 발화(1.0s) + 압축 침묵(~0.35s) ≈ 1.7s
        self.assertGreater(out_sec, 1.2)
        self.assertLess(out_sec, 2.3)

    def test_encode_wav_header(self) -> None:
        samples = _make_tone(0.25, 2000)
        wav_bytes = encode_wav_bytes(samples, SAMPLE_RATE)
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            self.assertEqual(wf.getnchannels(), 1)
            self.assertEqual(wf.getsampwidth(), 2)
            self.assertEqual(wf.getframerate(), SAMPLE_RATE)
            self.assertEqual(wf.getnframes(), samples.size)


class TestTranscriber(unittest.TestCase):
    def test_build_transcription_config_smart_and_verbatim(self) -> None:
        smart_cfg = AppConfig(
            transcription_mode="smart",
            language_mode="auto",
            custom_vocabulary=["Gemini", "달빛 연구소", "gemini"],
        )
        tc_smart = build_transcription_config(smart_cfg)
        self.assertEqual(tc_smart["mode"], "smart")
        self.assertEqual(tc_smart["language_codes"], [])
        self.assertEqual(tc_smart["custom_vocabulary"], ["Gemini", "달빛 연구소"])

        verb_cfg = AppConfig(
            transcription_mode="verbatim",
            language_mode="ko_en",
            custom_vocabulary=[],
        )
        tc_verb = build_transcription_config(verb_cfg)
        self.assertEqual(tc_verb["mode"], {"type": "verbatim"})
        self.assertEqual(tc_verb["language_codes"], ["ko-KR", "en-US"])
        self.assertNotIn("custom_vocabulary", tc_verb)

        ko_cfg = AppConfig(language_mode="ko")
        self.assertEqual(build_transcription_config(ko_cfg)["language_codes"], ["ko-KR"])

    def test_estimate_cost_krw(self) -> None:
        usd, krw = estimate_cost_krw(3600.0, krw_rate=1450.0)
        self.assertAlmostEqual(usd, 0.19, places=4)
        self.assertEqual(krw, 276)


class TestHotkey(unittest.TestCase):
    def test_parse_hotkey(self) -> None:
        self.assertEqual(parse_hotkey("Ctrl+Alt+Space"), frozenset({"ctrl", "alt", "space"}))
        self.assertEqual(parse_hotkey("LCTRL + F9"), frozenset({"ctrl", "f9"}))

    def test_toggle_edge_trigger_and_cancel(self) -> None:
        events: list[str] = []
        tracker = HotkeyStateTracker(
            hotkey="ctrl+alt+space",
            trigger_mode="toggle",
            on_toggle=lambda: events.append("toggle"),
            on_cancel=lambda: events.append("cancel"),
        )
        tracker.handle_press("ctrl")
        tracker.handle_press("alt")
        tracker.handle_press("space")
        tracker.handle_press("space")  # OS 키 반복 무시 확인
        self.assertEqual(events, ["toggle"])

        tracker.handle_release("space")
        tracker.handle_press("space")
        self.assertEqual(events, ["toggle", "toggle"])

        tracker.handle_press("esc")
        self.assertEqual(events, ["toggle", "toggle", "cancel"])

    def test_push_to_talk_start_stop(self) -> None:
        events: list[str] = []
        tracker = HotkeyStateTracker(
            hotkey="ctrl+alt+space",
            trigger_mode="push_to_talk",
            on_ptt_start=lambda: events.append("start"),
            on_ptt_stop=lambda: events.append("stop"),
        )
        tracker.handle_press("ctrl")
        tracker.handle_press("alt")
        tracker.handle_press("space")
        tracker.handle_press("space")
        self.assertEqual(events, ["start"])
        tracker.handle_release("space")
        tracker.handle_release("alt")
        self.assertEqual(events, ["start", "stop"])


if __name__ == "__main__":
    unittest.main()
