"""Speech services: Whisper STT shared across calls, and a client for the Tamil TTS server."""
from __future__ import annotations

import re
from collections.abc import AsyncGenerator

import aiohttp
from loguru import logger
from pipecat.frames.frames import (
    ErrorFrame,
    Frame,
    InputTransportMessageFrame,
    TTSAudioRawFrame,
    TTSSpeakFrame,
    TTSStoppedFrame,
    TranscriptionFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.settings import TTSSettings
from pipecat.services.tts_service import TTSService
from pipecat.services.whisper.stt import WhisperSTTService
from pipecat.transcriptions.language import Language

from . import booking

_WHISPER_MODELS: dict[tuple, object] = {}
# Emojis and markdown marks the AI sometimes writes despite the prompt; the voice would
# read them out or stumble on them.
_UNSPEAKABLE = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿️‍*#_`~]+")
WHISPER_DEVICE, WHISPER_COMPUTE = "cpu", "int8"


class _FastWhisper:
    """Wraps a faster-whisper model so every call uses greedy decoding (beam 1).
    Pipecat uses the library default (beam 5), which is several times slower on CPU."""

    def __init__(self, model):
        self._model = model

    def transcribe(self, audio, **kwargs):
        kwargs.setdefault("beam_size", 1)
        kwargs.setdefault("condition_on_previous_text", False)
        return self._model.transcribe(audio, **kwargs)

    def __getattr__(self, name):
        return getattr(self._model, name)


def preload_whisper(model: str) -> None:
    """Load the Whisper model at startup so the first call doesn't wait for it."""
    from faster_whisper import WhisperModel

    key = (model, WHISPER_DEVICE, WHISPER_COMPUTE)
    if key not in _WHISPER_MODELS:
        _WHISPER_MODELS[key] = _FastWhisper(
            WhisperModel(model, device=WHISPER_DEVICE, compute_type=WHISPER_COMPUTE))


class SharedWhisperSTTService(WhisperSTTService):
    """WhisperSTTService loads its model per instance (= per call). This keeps one
    loaded model per (model, device, compute type), shared between calls."""

    def __init__(self, **kwargs):
        super().__init__(device=WHISPER_DEVICE, compute_type=WHISPER_COMPUTE, **kwargs)

    def _load(self):
        key = (self._settings.model, self._device, self._compute_type)
        model = _WHISPER_MODELS.get(key)
        if model is None:
            super()._load()
            model = _WHISPER_MODELS[key] = _FastWhisper(self._model)
        self._model = model


class HttpTTSService(TTSService):
    """Client for a TTS HTTP server that takes {"text", "voice", "speaker_id"} and returns WAV.

    Matches the Piper HTTP server API. Running the voice as a separate server keeps
    heavy models out of the call app, lets it move to a GPU box later, and keeps Piper's
    GPL licence out of this app's process.
    """

    def __init__(self, *, url: str, session: aiohttp.ClientSession, voice: str,
                 speaker_id: int | None = None, language: Language = Language.TA, **kwargs):
        super().__init__(
            push_start_frame=True,
            push_stop_frames=True,
            settings=TTSSettings(model=None, voice=voice, language=language),
            **kwargs,
        )
        self._url = url
        self._session = session
        self._voice = voice
        self._speaker_id = speaker_id

    # Least-recently-used audio cache for repeated phrases (greetings, goodbyes, short
    # confirmations), shared by all calls: (url, voice, speaker, text) -> (sample_rate, pcm).
    # ~300 entries of a few seconds each is roughly 50-100 MB.
    _cache: dict[tuple, tuple[int, bytes]] = {}
    CACHE_MAX_ENTRIES = 300
    CACHE_MAX_TEXT = 200

    def can_generate_metrics(self) -> bool:
        return True

    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame, None]:
        text = _UNSPEAKABLE.sub("", text)
        if not text.strip():
            return
        key =(self._url, self._voice, self._speaker_id, text.strip())
        cached = self._cache.pop(key, None)
        if cached:
            self._cache[key] = cached  # mark as recently used
            sample_rate, pcm = cached
            for i in range(0, len(pcm), self.chunk_size):
                yield TTSAudioRawFrame(pcm[i:i + self.chunk_size], sample_rate, 1, context_id=context_id)
            return

        payload: dict = {"text": text, "voice": self._voice}
        if self._speaker_id is not None:
            payload["speaker_id"] = self._speaker_id
        try:
            async with self._session.post(self._url, json=payload) as resp:
                if resp.status != 200:
                    yield ErrorFrame(error=f"TTS server error {resp.status}: {await resp.text()}")
                    yield TTSStoppedFrame(context_id=context_id)
                    return
                await self.start_tts_usage_metrics(text)
                pcm = bytearray()
                sample_rate = None
                async for frame in self._stream_audio_frames_from_iterator(
                    resp.content.iter_chunked(self.chunk_size),
                    strip_wav_header=True,
                    context_id=context_id,
                ):
                    await self.stop_ttfb_metrics()
                    if isinstance(frame, TTSAudioRawFrame):
                        pcm.extend(frame.audio)
                        sample_rate = frame.sample_rate
                    yield frame
                if sample_rate and pcm and len(key[3]) <= self.CACHE_MAX_TEXT:
                    if len(self._cache) >= self.CACHE_MAX_ENTRIES:
                        self._cache.pop(next(iter(self._cache)))  # drop least recently used
                    self._cache[key] = (sample_rate, bytes(pcm))
        except Exception as e:  # noqa: BLE001 - surface any failure as an ErrorFrame
            logger.error(f"{self} TTS request failed: {e}")
            yield ErrorFrame(error=f"TTS request failed: {e}")
        finally:
            await self.stop_ttfb_metrics()


class TimeHint(FrameProcessor):
    """Adds the time in digits after a caller's Tamil time words, before the AI reads them:
    'காலை பதினோரு மணி' -> 'காலை பதினோரு மணி (காலை 11 மணி)'. The AI once turned பதினோரு
    into 10 and booked the wrong hour."""

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame) and (hint := booking.time_hint(frame.text)):
            frame.text = f"{frame.text.rstrip()} ({hint})"
        await self.push_frame(frame, direction)


class GreetOnMediaStart(FrameProcessor):
    """Speaks the greeting as soon as Asterisk reports the audio stream is ready
    (MEDIA_START). Speaking earlier would lose audio; waiting for the LLM would add delay."""

    def __init__(self, greeting: str):
        super().__init__()
        self._greeting = greeting
        self._done = False

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)
        if (not self._done and isinstance(frame, InputTransportMessageFrame)
                and isinstance(frame.message, dict)
                and frame.message.get("event") == "MEDIA_START"):
            self._done = True
            await self.push_frame(TTSSpeakFrame(self._greeting))
