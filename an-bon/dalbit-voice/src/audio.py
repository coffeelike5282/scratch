"""마이크 녹음, 실시간 음량 계산, 무음 제거/압축 및 WAV 인코딩."""

from __future__ import annotations

import io
import logging
import threading
import time
import wave
from typing import Callable

import numpy as np

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
CHANNELS = 1
MIN_ACTIVE_SECONDS = 0.15
DEFAULT_SILENCE_THRESHOLD = 320  # int16 RMS 기준 (~1% FS)


def list_input_devices() -> list[tuple[int, str]]:
    """시스템에서 사용 가능한 마이크 입력 장치 (index, name) 목록을 반환한다."""
    import sounddevice as sd

    devices: list[tuple[int, str]] = []
    try:
        for idx, info in enumerate(sd.query_devices()):
            if info.get("max_input_channels", 0) > 0:
                name = str(info.get("name", f"Device {idx}")).strip()
                devices.append((idx, name))
    except Exception as exc:
        logger.warning("입력 장치 목록 조회 실패: %s", exc)
    return devices


def calculate_rms_level(samples: np.ndarray) -> float:
    """int16 샘플 블록의 정규화된 음량 레벨(0.0 ~ 1.0)을 반환한다."""
    if samples.size == 0:
        return 0.0
    float_data = samples.astype(np.float32)
    rms = float(np.sqrt(np.mean(float_data * float_data)))
    # 일반 말소리 RMS(약 800~6000)를 직관적인 막대 높이로 스케일링
    scaled = rms / 4500.0
    return max(0.0, min(1.0, scaled))


def trim_silence_samples(
    samples: np.ndarray,
    sample_rate: int = SAMPLE_RATE,
    threshold: int = DEFAULT_SILENCE_THRESHOLD,
    frame_ms: int = 30,
    pad_ms: int = 180,
    max_pause_sec: float = 1.2,
    compressed_pause_sec: float = 0.35,
) -> tuple[np.ndarray, bool]:
    """앞뒤 무음을 제거하고 1.2초 초과 긴 침묵을 0.35초로 압축한다.

    반환값: (처리된 int16 1D 배열, is_silent)
    """
    if samples.size == 0:
        return np.array([], dtype=np.int16), True

    mono = np.asarray(samples, dtype=np.int16).reshape(-1)
    frame_size = max(1, int(sample_rate * frame_ms / 1000))
    total_frames = int(np.ceil(mono.size / frame_size))

    active_flags = np.zeros(total_frames, dtype=bool)
    for i in range(total_frames):
        start = i * frame_size
        end = min(mono.size, start + frame_size)
        seg = mono[start:end].astype(np.float32)
        rms = float(np.sqrt(np.mean(seg * seg)))
        if rms >= threshold:
            active_flags[i] = True

    active_indices = np.flatnonzero(active_flags)
    if active_indices.size == 0:
        return np.array([], dtype=np.int16), True

    active_seconds = (active_indices.size * frame_ms) / 1000.0
    if active_seconds < MIN_ACTIVE_SECONDS:
        # 매우 짧은 클릭음/숨소리만 들어온 경우 무음으로 간주
        overall_rms = float(np.sqrt(np.mean(mono.astype(np.float32) ** 2)))
        if overall_rms < threshold * 1.5 and active_indices.size <= 2:
            return np.array([], dtype=np.int16), True

    pad_frames = max(1, int(pad_ms / frame_ms))
    first_frame = max(0, int(active_indices[0]) - pad_frames)
    last_frame = min(total_frames - 1, int(active_indices[-1]) + pad_frames)

    max_pause_frames = max(1, int(max_pause_sec * 1000 / frame_ms))
    keep_pause_frames = max(1, int(compressed_pause_sec * 1000 / frame_ms))

    # run 단위 압축: max_pause_sec 초과 침묵만 compressed_pause_sec로 축소
    refined: list[np.ndarray] = []
    idx = first_frame
    while idx <= last_frame:
        if active_flags[idx]:
            start = idx * frame_size
            end = min(mono.size, start + frame_size)
            refined.append(mono[start:end])
            idx += 1
            continue
        run_start = idx
        while idx <= last_frame and not active_flags[idx]:
            idx += 1
        run_len = idx - run_start
        keep_len = keep_pause_frames if run_len > max_pause_frames else run_len
        start = run_start * frame_size
        end = min(mono.size, (run_start + keep_len) * frame_size)
        refined.append(mono[start:end])

    if not refined:
        return np.array([], dtype=np.int16), True

    return np.concatenate(refined).astype(np.int16), False


def encode_wav_bytes(samples: np.ndarray, sample_rate: int = SAMPLE_RATE) -> bytes:
    """int16 mono 배열을 표준 WAV(16kHz, 16-bit, mono) 바이트로 변환한다."""
    mono = np.asarray(samples, dtype=np.int16).reshape(-1)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(2)  # 16-bit
        wf.setframerate(sample_rate)
        wf.writeframes(mono.tobytes())
    return buf.getvalue()


class AudioRecorder:
    """sounddevice 기반 초경량 메모리 마이크 녹음기."""

    def __init__(
        self,
        sample_rate: int = SAMPLE_RATE,
        channels: int = CHANNELS,
        on_level: Callable[[float], None] | None = None,
    ) -> None:
        self.sample_rate = sample_rate
        self.channels = channels
        self.on_level = on_level
        self._lock = threading.Lock()
        self._chunks: list[np.ndarray] = []
        self._stream = None
        self._started_at: float = 0.0
        self._recording = False
        self._current_level: float = 0.0

    @property
    def is_recording(self) -> bool:
        return self._recording

    @property
    def current_level(self) -> float:
        return self._current_level

    @property
    def elapsed_seconds(self) -> float:
        if not self._recording:
            return 0.0
        return max(0.0, time.monotonic() - self._started_at)

    def start(self, device_index: int | None = None) -> None:
        import sounddevice as sd

        with self._lock:
            if self._recording:
                return
            self._chunks = []
            self._current_level = 0.0

            def _callback(indata: np.ndarray, frames: int, time_info, status) -> None:
                if status:
                    logger.debug("오디오 입력 상태: %s", status)
                chunk = indata.copy().reshape(-1)
                self._chunks.append(chunk)
                level = calculate_rms_level(chunk)
                self._current_level = level
                if self.on_level:
                    try:
                        self.on_level(level)
                    except Exception:
                        pass

            self._stream = sd.InputStream(
                samplerate=self.sample_rate,
                channels=self.channels,
                dtype="int16",
                device=device_index,
                blocksize=int(self.sample_rate * 0.05),
                callback=_callback,
            )
            self._stream.start()
            self._started_at = time.monotonic()
            self._recording = True

    def stop(self, trim_silence: bool = True) -> tuple[bytes, float, bool]:
        """녹음을 중지하고 (wav_bytes, duration_sec, is_silent)를 반환한다."""
        with self._lock:
            stream = self._stream
            self._stream = None
            was_recording = self._recording
            self._recording = False
            chunks = self._chunks
            self._chunks = []
            self._current_level = 0.0

        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception as exc:
                logger.warning("오디오 스트림 종료 중 경고: %s", exc)

        if not was_recording or not chunks:
            return b"", 0.0, True

        samples = np.concatenate(chunks).astype(np.int16).reshape(-1)
        if trim_silence:
            processed, is_silent = trim_silence_samples(samples, sample_rate=self.sample_rate)
            if is_silent:
                return b"", 0.0, True
        else:
            overall_rms = float(np.sqrt(np.mean(samples.astype(np.float32) ** 2)))
            if samples.size == 0 or overall_rms < DEFAULT_SILENCE_THRESHOLD * 0.5:
                return b"", 0.0, True
            processed = samples

        duration_sec = processed.size / float(self.sample_rate)
        wav_bytes = encode_wav_bytes(processed, sample_rate=self.sample_rate)
        return wav_bytes, duration_sec, False

    def cancel(self) -> None:
        """녹음을 취소하고 버퍼를 폐기한다."""
        with self._lock:
            stream = self._stream
            self._stream = None
            self._recording = False
            self._chunks = []
            self._current_level = 0.0

        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
