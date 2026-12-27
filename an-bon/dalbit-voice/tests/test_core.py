"""달빛 보이스 코어 및 OAuth 2.0 모듈 단위 테스트."""

from __future__ import annotations

import io
import json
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
from src.hotkey import HotkeyStateTracker, parse_hotkey, vk_to_token
from src.oauth import (
    OAuthManager,
    extract_project_id_from_secret,
    validate_client_secret_file,
)
from src.transcriber import (
    GeminiTranscriber,
    build_auth_headers,
    build_transcription_config,
    estimate_cost_krw,
    extract_interaction_text,
)


def _make_tone(seconds: float, amplitude: int = 3000, sr: int = SAMPLE_RATE) -> np.ndarray:
    t = np.linspace(0, seconds, int(sr * seconds), endpoint=False)
    return (np.sin(2 * np.pi * 440 * t) * amplitude).astype(np.int16)


def _make_silence(seconds: float, sr: int = SAMPLE_RATE) -> np.ndarray:
    return np.zeros(int(sr * seconds), dtype=np.int16)


class TestConfig(unittest.TestCase):
    def test_save_load_oauth_and_legacy_api_key_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            secret_path = tmp_dir / "client_secret.json"
            secret_path.write_text(
                json.dumps(
                    {
                        "installed": {
                            "client_id": "abc.apps.googleusercontent.com",
                            "client_secret": "xyz",
                            "project_id": "dalbit-proj-123",
                        }
                    }
                ),
                encoding="utf-8",
            )
            cfg_path = tmp_dir / "config.json"
            # 구버전 api_key가 섞여 있는 파일도 안전하게 로드되는지 확인
            cfg_path.write_text(
                json.dumps(
                    {
                        "api_key": "legacy-ignored-key",
                        "oauth_client_secret_path": str(secret_path),
                        "trigger_mode": "push_to_talk",
                        "hotkey": "Ctrl+Shift+Space",
                        "transcription_mode": "verbatim",
                        "language_mode": "ko_en",
                        "custom_vocabulary": ["달빛마루", "달빛마루", "  Gemini  ", ""],
                        "total_audio_seconds": 120.5,
                    }
                ),
                encoding="utf-8",
            )
            loaded = load_config(cfg_path)
            self.assertEqual(loaded.trigger_mode, "push_to_talk")
            self.assertEqual(loaded.hotkey, "ctrl+shift+space")
            self.assertEqual(loaded.transcription_mode, "verbatim")
            self.assertEqual(loaded.language_mode, "ko_en")
            self.assertEqual(loaded.custom_vocabulary, ["달빛마루", "Gemini"])
            self.assertAlmostEqual(loaded.total_audio_seconds, 120.5)
            self.assertEqual(loaded.effective_client_secret_path(), secret_path)
            self.assertEqual(loaded.effective_quota_project_id(), "dalbit-proj-123")

            loaded.oauth_quota_project_id = "override-proj"
            loaded.oauth_account_email = "boss@example.com"
            save_config(loaded, cfg_path)
            reloaded = load_config(cfg_path)
            self.assertEqual(reloaded.effective_quota_project_id(), "override-proj")
            self.assertEqual(reloaded.oauth_account_email, "boss@example.com")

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


class TestOAuth(unittest.TestCase):
    def test_validate_and_extract_project_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "client_secret.json"
            p.write_text(
                json.dumps(
                    {
                        "installed": {
                            "client_id": "id-123",
                            "client_secret": "sec-456",
                            "project_id": "my-gcp-project",
                        }
                    }
                ),
                encoding="utf-8",
            )
            ok, _ = validate_client_secret_file(p)
            self.assertTrue(ok)
            self.assertEqual(extract_project_id_from_secret(p), "my-gcp-project")

            bad = Path(tmp) / "bad.json"
            bad.write_text(json.dumps({"hello": "world"}), encoding="utf-8")
            ok_bad, msg_bad = validate_client_secret_file(bad)
            self.assertFalse(ok_bad)
            self.assertTrue(msg_bad)

    def test_oauth_manager_refresh_and_logout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            token_path = Path(tmp) / "token.json"
            fake_creds = mock.MagicMock()
            fake_creds.valid = False
            fake_creds.refresh_token = "ref-token"
            fake_creds.token = "fresh-access-token"
            fake_creds.to_json.return_value = json.dumps({"token": "fresh-access-token"})

            def _refresh(_req):
                fake_creds.valid = True

            fake_creds.refresh.side_effect = _refresh

            token_path.write_text("{}", encoding="utf-8")
            with mock.patch("src.oauth.Credentials.from_authorized_user_file", return_value=fake_creds):
                mgr = OAuthManager(token_path=token_path)
                self.assertTrue(mgr.is_logged_in())
                tok = mgr.get_access_token()
                self.assertEqual(tok, "fresh-access-token")
                fake_creds.refresh.assert_called_once()

                mgr.logout()
                self.assertFalse(mgr.is_logged_in())
                self.assertFalse(token_path.exists())


class TestAudio(unittest.TestCase):
    def test_pure_silence_detected(self) -> None:
        samples = _make_silence(2.0)
        out, is_silent = trim_silence_samples(samples, SAMPLE_RATE)
        self.assertTrue(is_silent)
        self.assertEqual(out.size, 0)

    def test_leading_trailing_trim_and_long_pause_compress(self) -> None:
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

    def test_extract_interaction_text_variants(self) -> None:
        self.assertEqual(extract_interaction_text({"output_text": " 안녕하세요 "}), "안녕하세요")
        self.assertEqual(
            extract_interaction_text(
                {
                    "steps": [
                        {"type": "thought", "content": [{"type": "text", "text": "internal"}]},
                        {"type": "model_output", "content": [{"type": "text", "text": "첫 문장"}]},
                        {"type": "model_output", "content": [{"type": "text", "text": "두번째 문장"}]},
                    ]
                }
            ),
            "첫 문장 두번째 문장",
        )
        self.assertEqual(
            extract_interaction_text({"outputs": [{"type": "text", "text": "레거시 출력"}]}),
            "레거시 출력",
        )
        self.assertEqual(extract_interaction_text({}), "")

    def test_build_auth_headers_and_transcribe_wav_mock(self) -> None:
        headers = build_auth_headers("tok-abc", "proj-999")
        self.assertEqual(headers["Authorization"], "Bearer tok-abc")
        self.assertEqual(headers["x-goog-user-project"], "proj-999")

        fake_oauth = mock.MagicMock()
        fake_oauth.get_access_token.return_value = "tok-xyz"
        transcriber = GeminiTranscriber(fake_oauth)

        fake_resp = mock.MagicMock()
        fake_resp.ok = True
        fake_resp.json.return_value = {
            "steps": [{"type": "model_output", "content": [{"type": "text", "text": "테스트 결과"}]}]
        }
        cfg = AppConfig(oauth_quota_project_id="my-quota-proj")
        wav_bytes = encode_wav_bytes(_make_tone(0.1), SAMPLE_RATE)

        with mock.patch("src.transcriber.requests.post", return_value=fake_resp) as mock_post:
            result = transcriber.transcribe_wav(wav_bytes, cfg)
            self.assertEqual(result, "테스트 결과")
            sent_headers = mock_post.call_args.kwargs["headers"]
            sent_body = mock_post.call_args.kwargs["json"]
            self.assertEqual(sent_headers["Authorization"], "Bearer tok-xyz")
            self.assertEqual(sent_headers["x-goog-user-project"], "my-quota-proj")
            self.assertEqual(sent_body["model"], "gemini-transcribe-1")
            self.assertFalse(sent_body["store"])

    def test_estimate_cost_krw(self) -> None:
        usd, krw = estimate_cost_krw(3600.0, krw_rate=1450.0)
        self.assertAlmostEqual(usd, 0.19, places=4)
        self.assertEqual(krw, 276)


class TestHotkey(unittest.TestCase):
    def test_parse_hotkey_and_vk_mapping(self) -> None:
        self.assertEqual(parse_hotkey("Ctrl+Alt+Space"), frozenset({"ctrl", "alt", "space"}))
        self.assertEqual(parse_hotkey("LCTRL + F9"), frozenset({"ctrl", "f9"}))
        self.assertEqual(vk_to_token(0x20), "space")
        self.assertEqual(vk_to_token(0xA2), "ctrl")
        self.assertEqual(vk_to_token(0xA0), "shift")
        self.assertEqual(vk_to_token(0x1B), "esc")
        self.assertEqual(vk_to_token(0x0D), "enter")
        self.assertEqual(vk_to_token(0x78), "f9")

    def test_toggle_edge_trigger_suppress_and_cancel(self) -> None:
        events: list[str] = []
        recording = {"active": False}
        tracker = HotkeyStateTracker(
            hotkey="ctrl+shift+space",
            trigger_mode="toggle",
            on_toggle=lambda: events.append("toggle"),
            on_cancel=lambda: events.append("cancel"),
            is_recording_fn=lambda: recording["active"],
        )
        # 일반 단독 space는 차단하지 않음
        self.assertFalse(tracker.handle_press("space"))
        self.assertFalse(tracker.handle_release("space"))

        # 대기 중 Esc는 차단하지 않고 cancel도 미호출
        self.assertFalse(tracker.handle_press("esc"))
        self.assertFalse(tracker.handle_release("esc"))
        self.assertEqual(events, [])

        # ctrl+shift+space: modifier는 통과(False), space press/반복/release는 모두 차단(True)
        self.assertFalse(tracker.handle_press("ctrl"))
        self.assertFalse(tracker.handle_press("shift"))
        self.assertTrue(tracker.handle_press("space"))
        self.assertTrue(tracker.handle_press("space"))  # OS 키 반복
        self.assertEqual(events, ["toggle"])
        self.assertTrue(tracker.handle_release("space"))
        self.assertFalse(tracker.handle_release("shift"))
        self.assertFalse(tracker.handle_release("ctrl"))

        # 녹음 중 Esc는 차단(True)하고 cancel 호출, keyup도 차단(True)
        recording["active"] = True
        self.assertTrue(tracker.handle_press("esc"))
        self.assertEqual(events, ["toggle", "cancel"])
        self.assertTrue(tracker.handle_release("esc"))

    def test_enter_fixed_confirm_suppress(self) -> None:
        events: list[str] = []
        recording = {"active": False}
        tracker = HotkeyStateTracker(
            hotkey="ctrl+shift+space",
            trigger_mode="toggle",
            on_confirm=lambda: events.append("confirm"),
            is_recording_fn=lambda: recording["active"],
        )
        # 대기 중 Enter는 통과(False)하고 confirm 미호출
        self.assertFalse(tracker.handle_press("enter"))
        self.assertFalse(tracker.handle_release("enter"))
        self.assertEqual(events, [])

        # 녹음 중 Enter는 차단(True)하고 confirm 호출, keyup도 차단(True)
        recording["active"] = True
        self.assertTrue(tracker.handle_press("enter"))
        self.assertEqual(events, ["confirm"])
        self.assertTrue(tracker.handle_release("enter"))

    def test_single_function_key_suppress(self) -> None:
        events: list[str] = []
        tracker = HotkeyStateTracker(
            hotkey="f9",
            trigger_mode="toggle",
            on_toggle=lambda: events.append("toggle"),
        )
        self.assertTrue(tracker.handle_press("f9"))
        self.assertTrue(tracker.handle_release("f9"))
        self.assertEqual(events, ["toggle"])

    def test_push_to_talk_start_stop(self) -> None:
        events: list[str] = []
        tracker = HotkeyStateTracker(
            hotkey="ctrl+alt+space",
            trigger_mode="push_to_talk",
            on_ptt_start=lambda: events.append("start"),
            on_ptt_stop=lambda: events.append("stop"),
        )
        self.assertFalse(tracker.handle_press("ctrl"))
        self.assertFalse(tracker.handle_press("alt"))
        self.assertTrue(tracker.handle_press("space"))
        self.assertTrue(tracker.handle_press("space"))
        self.assertEqual(events, ["start"])
        self.assertTrue(tracker.handle_release("space"))
        self.assertFalse(tracker.handle_release("alt"))
        self.assertEqual(events, ["start", "stop"])


if __name__ == "__main__":
    unittest.main()
