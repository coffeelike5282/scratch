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


class TestCrypto(unittest.TestCase):
    def test_protect_unprotect_roundtrip_and_mask(self) -> None:
        from src.crypto import mask_secret, protect_secret, unprotect_secret

        raw = "AIzaSyTestSecretKey1234567890ABCDEFG"
        protected = protect_secret(raw)
        self.assertTrue(protected.startswith("dpapi:") or protected.startswith("plain:"))
        self.assertNotIn(raw, protected if protected.startswith("dpapi:") else "")
        self.assertEqual(unprotect_secret(protected), raw)
        self.assertEqual(protect_secret(""), "")
        self.assertEqual(unprotect_secret(""), "")
        self.assertEqual(mask_secret(raw), "AIzaSy...DEFG")
        self.assertEqual(mask_secret("short"), "****")


class TestQuota(unittest.TestCase):
    def test_day_key_estimate_and_summary(self) -> None:
        from datetime import datetime, timezone

        from src.quota import (
            estimate_remaining_minutes,
            format_free_quota_summary,
            get_quota_day_key,
        )

        # UTC 2026-12-27 07:00 == PST 2026-12-26 23:00
        key = get_quota_day_key(datetime(2026, 12, 27, 7, 0, tzinfo=timezone.utc))
        self.assertEqual(key, "2026-12-26")

        rem = estimate_remaining_minutes(0, avg_sec_per_request=20.0, daily_limit=300)
        self.assertAlmostEqual(rem, 100.0, places=2)
        self.assertIn("0 / 300회", format_free_quota_summary(0, 0.0))
        self.assertIn("10 / 300회", format_free_quota_summary(10, 200.0))
        self.assertIn("한도 도달", format_free_quota_summary(300, 6000.0))

    def test_record_usage_rollover(self) -> None:
        from datetime import datetime, timezone

        cfg = AppConfig()
        d1 = datetime(2026, 12, 26, 20, 0, tzinfo=timezone.utc)
        d2 = datetime(2026, 12, 28, 20, 0, tzinfo=timezone.utc)
        cfg.record_transcription_usage(15.0, now=d1)
        cfg.record_transcription_usage(25.0, now=d1)
        self.assertEqual(cfg.daily_request_count, 2)
        self.assertAlmostEqual(cfg.daily_audio_seconds, 40.0, places=2)
        self.assertAlmostEqual(cfg.total_audio_seconds, 40.0, places=2)

        cfg.record_transcription_usage(10.0, now=d2)
        self.assertEqual(cfg.daily_request_count, 1)
        self.assertAlmostEqual(cfg.daily_audio_seconds, 10.0, places=2)
        self.assertAlmostEqual(cfg.total_audio_seconds, 50.0, places=2)


class TestConfigMigration(unittest.TestCase):
    def test_existing_oauth_migrates_and_fresh_defaults_to_api_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fresh_dir = Path(tmp) / "fresh"
            fresh_dir.mkdir()
            fresh_cfg = load_config(fresh_dir / "config.json")
            self.assertEqual(fresh_cfg.auth_mode, "api_key")
            self.assertFalse(fresh_cfg.onboarding_completed)
            self.assertTrue(fresh_cfg.install_id)

            oauth_dir = Path(tmp) / "existing_oauth"
            oauth_dir.mkdir()
            (oauth_dir / "token.json").write_text("{}", encoding="utf-8")
            (oauth_dir / "config.json").write_text(
                json.dumps({"hotkey": "f9", "oauth_account_email": "boss@example.com"}),
                encoding="utf-8",
            )
            migrated = load_config(oauth_dir / "config.json")
            self.assertEqual(migrated.auth_mode, "oauth")
            self.assertTrue(migrated.onboarding_completed)
            self.assertEqual(migrated.hotkey, "f9")


class TestProviders(unittest.TestCase):
    def test_api_key_provider_and_format_validation(self) -> None:
        from src.providers.api_key_provider import ApiKeyProvider, validate_api_key_format

        fake_key = "AIzaSyFakeKeyForUnitTest1234567890ABCD"
        self.assertTrue(validate_api_key_format(fake_key))
        self.assertFalse(validate_api_key_format("sk-not-google"))

        cfg = AppConfig(auth_mode="api_key")
        cfg.set_api_key(fake_key)
        fake_http = mock.MagicMock()
        fake_resp = mock.MagicMock()
        fake_resp.ok = True
        fake_resp.json.return_value = {"output_text": "무료 API 키 결과"}
        fake_http.post.return_value = fake_resp

        provider = ApiKeyProvider(http_client=fake_http)
        self.assertTrue(provider.is_ready(cfg))
        res = provider.transcribe_wav(encode_wav_bytes(_make_tone(0.1), SAMPLE_RATE), cfg, duration_sec=0.1)
        self.assertEqual(res.text, "무료 API 키 결과")
        self.assertEqual(res.provider_id, "api_key")
        sent_headers = fake_http.post.call_args.kwargs["headers"]
        self.assertEqual(sent_headers["x-goog-api-key"], fake_key)

    def test_paid_pass_provider_and_router(self) -> None:
        from src.providers.paid_pass_provider import PaidPassProvider
        from src.transcriber import ProviderRouter

        cfg = AppConfig(auth_mode="paid_pass")
        cfg.set_pass_token("pass-tok-xyz")
        fake_http = mock.MagicMock()
        fake_resp = mock.MagicMock()
        fake_resp.ok = True
        fake_resp.json.return_value = {
            "text": "유료 패스 변환 성공",
            "duration_sec": 3.5,
            "remaining_minutes": 1196.5,
        }
        fake_http.post.return_value = fake_resp

        provider = PaidPassProvider(http_client=fake_http)
        self.assertTrue(provider.is_ready(cfg))
        res = provider.transcribe_wav(encode_wav_bytes(_make_tone(0.1), SAMPLE_RATE), cfg, duration_sec=3.5)
        self.assertEqual(res.text, "유료 패스 변환 성공")
        self.assertAlmostEqual(res.remaining_minutes or 0.0, 1196.5, places=1)
        self.assertEqual(fake_http.post.call_args.kwargs["headers"]["Authorization"], "Bearer pass-tok-xyz")

        fake_oauth = mock.MagicMock()
        router = ProviderRouter(fake_oauth)
        self.assertEqual(router.get_provider(AppConfig(auth_mode="api_key")).provider_id, "api_key")
        self.assertEqual(router.get_provider(AppConfig(auth_mode="oauth")).provider_id, "oauth")
        self.assertEqual(router.get_provider(AppConfig(auth_mode="paid_pass")).provider_id, "paid_pass")

    def test_classify_error_short_hud_messages_and_retryable(self) -> None:
        import requests as req

        from src.providers.base import GeminiAPIError, classify_error

        cases = [
            (req.exceptions.ConnectionError("DNS fail"), "api_key", "인터넷 연결 없음", "network", True),
            (req.exceptions.Timeout("timed out"), "api_key", "요청 시간 초과", "timeout", True),
            (GeminiAPIError(429, "quota"), "api_key", "오늘 무료 한도 초과", "quota_429", True),
            (GeminiAPIError(429, "quota"), "oauth", "API 한도 초과", "quota_429", True),
            (GeminiAPIError(401, "invalid"), "api_key", "API 키 확인 필요", "auth", False),
            (GeminiAPIError(402, "exhausted"), "paid_pass", "패스 잔여시간 부족", "quota_402", False),
        ]
        for exc, mode, expected_hud, expected_kind, expected_retry in cases:
            hud_msg, detail_msg, kind, retryable = classify_error(exc, auth_mode=mode)
            self.assertEqual(hud_msg, expected_hud)
            self.assertLessEqual(len(hud_msg), 13)
            self.assertEqual(kind, expected_kind)
            self.assertEqual(retryable, expected_retry)
            self.assertTrue(detail_msg)


class TestAnalytics(unittest.TestCase):
    def test_opt_out_whitelist_and_failure_safety(self) -> None:
        import requests as req

        from src.analytics import AnalyticsClient, sanitize_properties

        cleaned = sanitize_properties(
            {
                "auth_mode": "api_key",
                "duration_bucket": "5-15s",
                "text": "절대 보내면 안 됨",
                "api_key": "AIzaSecret",
                "email": "user@example.com",
            }
        )
        self.assertEqual(cleaned, {"auth_mode": "api_key", "duration_bucket": "5-15s"})

        cfg_off = AppConfig(auth_mode="api_key", analytics_enabled=False, install_id="inst-1")
        client_off = AnalyticsClient(
            get_config=lambda: cfg_off,
            posthog_api_key="phc_test",
            async_send=False,
        )
        with mock.patch("src.analytics.requests.post") as mock_post:
            client_off.track("app_started", {"text": "secret"})
            mock_post.assert_not_called()

        cfg_on = AppConfig(auth_mode="api_key", analytics_enabled=True, install_id="inst-2")
        client_on = AnalyticsClient(
            get_config=lambda: cfg_on,
            posthog_api_key="phc_test",
            async_send=False,
        )
        with mock.patch("src.analytics.requests.post", side_effect=req.exceptions.ConnectionError("offline")) as mock_post:
            # 네트워크 장애 시에도 예외 없이 조용히 무시되어야 한다.
            client_on.track("transcription_succeeded", {"text": "secret", "api_key": "x", "duration_bucket": "0-5s"})
            mock_post.assert_called_once()
            sent_props = mock_post.call_args.kwargs["json"]["properties"]
            self.assertNotIn("text", sent_props)
            self.assertNotIn("api_key", sent_props)
            self.assertEqual(sent_props["duration_bucket"], "0-5s")


class TestFeatureFlags(unittest.TestCase):
    def test_paid_pass_ui_flag_default_hidden_and_env_override(self) -> None:
        from src.features import is_paid_pass_ui_enabled

        with mock.patch.dict("os.environ", {}, clear=False):
            import os

            os.environ.pop("DALBIT_ENABLE_PAID_UI", None)
            self.assertFalse(is_paid_pass_ui_enabled())
        with mock.patch.dict("os.environ", {"DALBIT_ENABLE_PAID_UI": "1"}, clear=False):
            self.assertTrue(is_paid_pass_ui_enabled())
        with mock.patch.dict("os.environ", {"DALBIT_ENABLE_PAID_UI": "0"}, clear=False):
            self.assertFalse(is_paid_pass_ui_enabled())


if __name__ == "__main__":
    unittest.main()
