import os
import re
from pathlib import Path
from typing import AsyncIterator
import httpx
from dotenv import load_dotenv

from voice.config import VoiceConfig
from voice.speech_format import sanitize_for_speech

load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env")

_ABBREVIATIONS = {
    "mr.", "mrs.", "ms.", "dr.", "prof.", "sr.", "jr.",
    "vs.", "etc.", "e.g.", "i.e.", "u.s.", "a.m.", "p.m.",
}
_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002700-\U000027BF"
    "\U00002600-\U000026FF"
    "]+",
    flags=re.UNICODE,
)


def clean_spoken_chunk(text: str) -> str:
    cleaned = sanitize_for_speech(text)
    cleaned = _EMOJI_RE.sub("", cleaned)
    return re.sub(r"\s{2,}", " ", cleaned).strip()


class SentenceChunker:
    def __init__(self) -> None:
        self._buffer: str = ""
        self._emitted_first: bool = False

    def feed(self, token: str) -> list[str]:
        if not token:
            return []
        self._buffer += token
        out: list[str] = []

        while True:
            chunk = self._try_pop_sentence()
            if chunk is None:
                break
            cleaned = clean_spoken_chunk(chunk)
            if cleaned:
                out.append(cleaned)
                self._emitted_first = True

        return out

    def flush(self) -> str | None:
        if not self._buffer.strip():
            self._buffer = ""
            return None
        cleaned = clean_spoken_chunk(self._buffer)
        self._buffer = ""
        return cleaned or None

    def _try_pop_sentence(self) -> str | None:
        buf = self._buffer
        min_chars = 25 if not self._emitted_first else 40
        min_words = 4 if not self._emitted_first else 1

        for i, ch in enumerate(buf):
            if ch not in ".?!":
                continue
            if i + 1 >= len(buf) or not buf[i + 1].isspace():
                continue

            if ch == ".":
                if i > 0 and buf[i - 1].isdigit() and i + 1 < len(buf) and buf[i + 1].isdigit():
                    continue
                prefix = buf[: i + 1].rstrip()
                last_word = prefix.split()[-1].lower() if prefix.split() else ""
                if last_word in _ABBREVIATIONS:
                    continue

            candidate = buf[: i + 1].strip()
            if not self._emitted_first:
                if len(candidate.split()) < min_words and len(candidate) < min_chars:
                    continue
            elif len(candidate) < min_chars:
                continue

            self._buffer = buf[i + 1:].lstrip()
            return candidate

        if not self._emitted_first and len(buf) > 60:
            comma_idx = buf.find(",", 25)
            if comma_idx != -1 and comma_idx + 1 < len(buf):
                candidate = buf[: comma_idx + 1].strip()
                self._buffer = buf[comma_idx + 1:].lstrip()
                return candidate

        if len(buf) >= 250:
            split_idx = buf.rfind(" ", 120, 250)
            if split_idx == -1:
                split_idx = 250
            candidate = buf[:split_idx].strip()
            self._buffer = buf[split_idx:].lstrip()
            return candidate

        return None


async def stream_deepgram_tts_pcm(
    text: str,
    config: VoiceConfig | None = None,
    client: httpx.AsyncClient | None = None,
) -> AsyncIterator[bytes]:
    cleaned = clean_spoken_chunk(text)
    if not cleaned:
        return

    cfg = config or VoiceConfig()
    api_key = os.getenv("DEEPGRAM_API_KEY")
    if not api_key:
        print("[voice.tts] DEEPGRAM_API_KEY missing; cannot stream Aura-2 PCM.")
        return

    url = (
        f"https://api.deepgram.com/v1/speak"
        f"?model={cfg.deepgram_tts_model}"
        f"&encoding={cfg.tts_encoding}"
        f"&sample_rate={cfg.tts_sample_rate}"
        f"&container={cfg.tts_container}"
    )
    headers = {
        "Authorization": f"Token {api_key}",
        "Content-Type": "application/json",
    }

    async def _stream_with(http_client: httpx.AsyncClient) -> AsyncIterator[bytes]:
        async with http_client.stream("POST", url, headers=headers, json={"text": cleaned}) as resp:
            if resp.status_code != 200:
                body = await resp.aread()
                print(f"[voice.tts] Deepgram Aura-2 error {resp.status_code}: {body[:200]!r}")
                return

            remainder = b""
            async for chunk in resp.aiter_bytes(chunk_size=4096):
                if not chunk:
                    continue
                data = remainder + chunk
                even_len = len(data) - (len(data) % 2)
                if even_len > 0:
                    yield data[:even_len]
                remainder = data[even_len:]

    if client is not None:
        async for pcm in _stream_with(client):
            yield pcm
    else:
        async with httpx.AsyncClient(timeout=20.0) as local_client:
            async for pcm in _stream_with(local_client):
                yield pcm
