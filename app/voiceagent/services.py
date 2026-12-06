"""Speech services: Whisper STT shared across calls, and a client for the Tamil TTS server."""
from __future__ import annotations

import re
from collections.abc import AsyncGenerator
from types import SimpleNamespace

import aiohttp
from loguru import logger
from pipecat.frames.frames import (
    ErrorFrame,
    Frame,
    InputTransportMessageFrame,
    LLMContextFrame,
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
from .tools import GOODBYE_TA, intent_hint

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


class IntentHint(FrameProcessor):
    """Adds '(cancel request)' or '(saying goodbye)' after caller words that clearly mean that
    (see tools.intent_hint). The small AI often missed a misheard 'கேண்சல்' or 'அவலவுதான் நண்டி'."""

    def __init__(self, can_cancel: bool):
        super().__init__()
        self._can_cancel = can_cancel

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame) and (hint := intent_hint(frame.text, self._can_cancel)):
            frame.text = f"{frame.text.rstrip()} ({hint})"
        await self.push_frame(frame, direction)


class CallerIntents(FrameProcessor):
    """Handles two kinds of caller turns in code, between the caller's words and the AI, because
    the small AI often ignored them even with hints:
    - a clear cancel request: runs cancel_booking, which speaks its own Tamil reply;
    - a clear goodbye (incoming calls only): says goodbye and hangs up.
    Everything else goes to the AI as usual."""

    def __init__(self, control, cancel=None, goodbye: bool = True):
        super().__init__()
        self._control = control
        self._cancel = cancel          # the cancel_booking tool, or None if nothing can be booked
        self._goodbye = goodbye

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        # Speculative turns (not used here) must reach the AI unchanged.
        if isinstance(frame, LLMContextFrame) and not frame.speculation and not self._control.ending:
            messages = [m for m in frame.context.get_messages() if isinstance(m, dict)]
            if messages and messages[-1].get("role") == "user" and isinstance(messages[-1].get("content"), str):
                said = messages[-1]["content"]
                last_ai = next((m.get("content") for m in reversed(messages) if m.get("role") == "assistant"), "")
                hint = intent_hint(said, self._cancel is not None)
                if hint == "cancel request":
                    logger.info(f"caller asked to cancel: {said!r}")
                    await self._cancel(SimpleNamespace(arguments={}, context=frame.context, llm=self,
                                                       result_callback=_ignore))
                    return
                # "நன்றி" right after "...book பண்ணட்டுமா?" may be a yes: leave that to the AI.
                if hint == "saying goodbye" and self._goodbye and "பண்ணட்டுமா" not in str(last_ai or ""):
                    logger.info(f"caller said goodbye: {said!r}")
                    self._control.hang_up_after_speech()
                    await self.push_frame(TTSSpeakFrame(GOODBYE_TA))
                    return
        await self.push_frame(frame, direction)


async def _ignore(*args, **kwargs):
    pass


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
