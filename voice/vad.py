from collections import deque
import numpy as np
from voice.config import VoiceConfig


def pcm_bytes_to_float(pcm_bytes: bytes) -> np.ndarray:
    samples = np.frombuffer(pcm_bytes, dtype=np.int16)
    return samples.astype(np.float32) / 32768.0


class VoiceActivityDetector:
    def __init__(self, config: VoiceConfig | None = None):
        self.cfg = config or VoiceConfig()
        self.noise_floor: float = self.cfg.vad_min_rms * 0.4
        self._in_speech: bool = False

    def frame_rms(self, pcm_bytes: bytes) -> float:
        if not pcm_bytes:
            return 0.0
        audio = pcm_bytes_to_float(pcm_bytes)
        return float(np.sqrt(np.mean(audio * audio)))

    def is_speech(self, pcm_bytes: bytes) -> bool:
        rms = self.frame_rms(pcm_bytes)
        onset_threshold = max(
            self.cfg.vad_min_rms,
            self.noise_floor * self.cfg.vad_noise_multiplier,
        )
        sustain_threshold = max(
            self.cfg.vad_min_rms * 0.9,
            self.noise_floor * self.cfg.vad_sustain_multiplier,
        )
        threshold = sustain_threshold if self._in_speech else onset_threshold
        speech = rms >= threshold
        self._in_speech = speech

        if not speech:
            alpha = self.cfg.noise_ema_alpha
            updated = (1.0 - alpha) * self.noise_floor + alpha * rms
            self.noise_floor = max(0.0003, min(0.015, updated))

        return speech


class UtteranceRecorder:
    def __init__(self, config: VoiceConfig | None = None):
        self.cfg = config or VoiceConfig()
        pre_roll_frames = max(1, self.cfg.pre_roll_ms // self.cfg.frame_ms)
        self._pre_roll: deque[bytes] = deque(maxlen=pre_roll_frames)
        self._buffer: list[bytes] = []
        self._recording: bool = False
        self._speech_seen: bool = False
        self._speech_frames: int = 0
        self._silence_ms: int = 0
        self._elapsed_ms: int = 0

    def push_pre_roll(self, pcm_bytes: bytes) -> None:
        self._pre_roll.append(pcm_bytes)

    def snapshot_pcm(self) -> bytes:
        return b"".join(self._buffer)

    def start(self, seed_frames: list[bytes] | None = None) -> None:
        self._buffer = list(seed_frames) if seed_frames else list(self._pre_roll)
        self._recording = True
        self._speech_seen = False
        self._speech_frames = len(seed_frames) if seed_frames else 0
        self._silence_ms = 0
        self._elapsed_ms = 0

    def reset(self) -> None:
        self._buffer.clear()
        self._recording = False
        self._speech_seen = False
        self._speech_frames = 0
        self._silence_ms = 0
        self._elapsed_ms = 0

    def add_frame(self, pcm_bytes: bytes, is_speech: bool) -> tuple[bool, bytes | None]:
        if not self._recording:
            return False, None

        self._buffer.append(pcm_bytes)
        self._elapsed_ms += self.cfg.frame_ms

        if is_speech:
            self._speech_seen = True
            self._speech_frames += 1
            self._silence_ms = 0
        else:
            self._silence_ms += self.cfg.frame_ms

        max_ms = int(self.cfg.max_utterance_seconds * 1000)

        if self._elapsed_ms >= max_ms:
            if self._speech_frames < self.cfg.min_speech_frames:
                self.reset()
                return True, b""
            audio = b"".join(self._buffer)
            self.reset()
            return True, audio

        if self._speech_seen and self._silence_ms >= self.cfg.silence_timeout_ms:
            if self._speech_frames < self.cfg.min_speech_frames:
                self.reset()
                return True, b""
            audio = b"".join(self._buffer)
            self.reset()
            return True, audio

        if not self._speech_seen and self._elapsed_ms >= self.cfg.initial_speech_wait_ms:
            self.reset()
            return True, b""

        return False, None
