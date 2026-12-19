from dataclasses import dataclass, field
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env")


@dataclass(frozen=True)
class VoiceConfig:
    sample_rate: int = 16_000
    sample_width_bytes: int = 2
    frame_ms: int = 60

    dg_model: str = "nova-3"
    dg_encoding: str = "linear16"
    dg_channels: int = 1
    dg_endpointing_ms: int = 800
    dg_utterance_end_ms: int = 1800
    dg_keepalive_interval_s: float = 4.0
    dg_ring_buffer_seconds: float = 3.0
    dg_keyterms: tuple[str, ...] = ("Hey James", "James")

    commit_hold_ms: int = 900
    commit_hold_extend_ms: int = 1800
    wake_initial_speech_wait_s: float = 6.0
    followup_wait_s: float = 9.0

    deepgram_tts_model: str = "aura-2-apollo-en"
    tts_sample_rate: int = 24_000
    tts_encoding: str = "linear16"
    tts_container: str = "none"

    groq_voice_model: str = "openai/gpt-oss-20b"
    language: str = "en"
    min_command_chars: int = 2

    @property
    def frame_samples(self) -> int:
        return int(self.sample_rate * (self.frame_ms / 1000.0))

    @property
    def frame_bytes(self) -> int:
        return self.frame_samples * self.sample_width_bytes
