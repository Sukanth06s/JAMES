import asyncio
import json
import os
import time
from collections import deque
from pathlib import Path
from urllib.parse import quote, urlencode
from dotenv import load_dotenv
import websockets

from voice.config import VoiceConfig

load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env")


class DeepgramLiveClient:
    def __init__(self, event_queue: asyncio.Queue, config: VoiceConfig | None = None):
        self.cfg = config or VoiceConfig()
        self.event_queue = event_queue
        self._pcm_queue: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=120)
        max_ring_chunks = max(
            1, int((self.cfg.dg_ring_buffer_seconds * 1000.0) / self.cfg.frame_ms)
        )
        self._ring_buffer: deque[bytes] = deque(maxlen=max_ring_chunks)
        self._ws = None
        self._running = False
        self._runner_task: asyncio.Task | None = None
        self._last_audio_ts: float = 0.0

    def _build_url(self) -> str:
        params: list[tuple[str, str]] = [
            ("model", self.cfg.dg_model),
            ("encoding", self.cfg.dg_encoding),
            ("sample_rate", str(self.cfg.sample_rate)),
            ("channels", str(self.cfg.dg_channels)),
            ("interim_results", "true"),
            ("endpointing", str(self.cfg.dg_endpointing_ms)),
            ("utterance_end_ms", str(self.cfg.dg_utterance_end_ms)),
            ("vad_events", "true"),
            ("smart_format", "true"),
            ("punctuate", "true"),
        ]
        for kt in self.cfg.dg_keyterms:
            params.append(("keyterm", kt))
        return f"wss://api.deepgram.com/v1/listen?{urlencode(params, quote_via=quote)}"

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._runner_task = asyncio.create_task(self._connect_loop())

    async def stop(self) -> None:
        self._running = False
        try:
            self._pcm_queue.put_nowait(None)
        except asyncio.QueueFull:
            pass
        if self._ws is not None:
            try:
                await self._ws.send(json.dumps({"type": "CloseStream"}))
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
        if self._runner_task is not None:
            self._runner_task.cancel()
            try:
                await self._runner_task
            except asyncio.CancelledError:
                pass
            self._runner_task = None

    def send_pcm(self, pcm_bytes: bytes) -> None:
        if not self._running or not pcm_bytes:
            return
        self._ring_buffer.append(pcm_bytes)
        if self._pcm_queue.full():
            try:
                self._pcm_queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            self._pcm_queue.put_nowait(pcm_bytes)
        except asyncio.QueueFull:
            pass

    async def _connect_loop(self) -> None:
        api_key = os.getenv("DEEPGRAM_API_KEY")
        if not api_key:
            await self.event_queue.put({
                "type": "dg_error",
                "message": "DEEPGRAM_API_KEY is missing in .env.",
            })
            return

        backoff = 0.5
        while self._running:
            try:
                url = self._build_url()
                async with websockets.connect(
                    url,
                    additional_headers={"Authorization": f"Token {api_key}"},
                    ping_interval=None,
                ) as ws:
                    self._ws = ws
                    backoff = 0.5
                    self._last_audio_ts = time.monotonic()
                    print("[voice.stt] Connected to Deepgram Nova-3 live stream")

                    for buffered in list(self._ring_buffer):
                        await ws.send(buffered)
                        self._last_audio_ts = time.monotonic()

                    sender = asyncio.create_task(self._sender_loop(ws))
                    receiver = asyncio.create_task(self._receiver_loop(ws))
                    keepalive = asyncio.create_task(self._keepalive_loop(ws))

                    done, pending = await asyncio.wait(
                        {sender, receiver, keepalive},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    for task in pending:
                        task.cancel()
                        try:
                            await task
                        except asyncio.CancelledError:
                            pass
                    for task in done:
                        exc = task.exception()
                        if exc and not isinstance(exc, asyncio.CancelledError):
                            raise exc

            except asyncio.CancelledError:
                break
            except Exception as exc:
                if not self._running:
                    break
                print(f"[voice.stt] Deepgram WS disconnected ({exc}); reconnecting in {backoff:.1f}s")
                await asyncio.sleep(backoff)
                backoff = min(4.0, backoff * 2.0)
            finally:
                self._ws = None

    async def _sender_loop(self, ws) -> None:
        while self._running:
            chunk = await self._pcm_queue.get()
            if chunk is None:
                await ws.send(json.dumps({"type": "CloseStream"}))
                return
            await ws.send(chunk)
            self._last_audio_ts = time.monotonic()

    async def _keepalive_loop(self, ws) -> None:
        while self._running:
            await asyncio.sleep(1.0)
            if time.monotonic() - self._last_audio_ts >= self.cfg.dg_keepalive_interval_s:
                await ws.send(json.dumps({"type": "KeepAlive"}))
                self._last_audio_ts = time.monotonic()

    async def _receiver_loop(self, ws) -> None:
        async for raw in ws:
            if not isinstance(raw, str):
                continue
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                continue

            msg_type = data.get("type")
            if msg_type == "Results":
                channel = data.get("channel") or {}
                alts = channel.get("alternatives") or []
                if not alts:
                    continue
                alt = alts[0]
                transcript = (alt.get("transcript") or "").strip()
                confidence = float(alt.get("confidence") or 0.0)
                is_final = bool(data.get("is_final"))
                speech_final = bool(data.get("speech_final"))

                if is_final:
                    await self.event_queue.put({
                        "type": "dg_final",
                        "text": transcript,
                        "confidence": confidence,
                        "speech_final": speech_final,
                    })
                elif transcript:
                    await self.event_queue.put({
                        "type": "dg_interim",
                        "text": transcript,
                        "confidence": confidence,
                    })
            elif msg_type == "UtteranceEnd":
                await self.event_queue.put({"type": "dg_utterance_end"})
            elif msg_type == "SpeechStarted":
                await self.event_queue.put({"type": "dg_speech_started"})
