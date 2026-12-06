"""Call control: finish speaking, then hang up or transfer; keypad (IVR) menus.

Transfer works without extra Asterisk APIs: the app records "transfer:<number>" for the call
and ends its side. Asterisk's dialplan then continues (Dial option g), asks the app
GET /calls/<id>/next, and dials the staff number. See asterisk/extensions.conf.
"""
from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable

from loguru import logger
from pipecat.frames.frames import (
    EndWorkerFrame,
    Frame,
    InputDTMFFrame,
    TTSAudioRawFrame,
    TTSSpeakFrame,
    TTSStoppedFrame,
)
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from . import phone

# asterisk call id -> (action, created_at). Read once by Asterisk after the AI hangs up.
_NEXT_ACTIONS: dict[str, tuple[str, float]] = {}
_NEXT_TTL_SECS = 120
_TRANSFER_TARGET = re.compile(r"^\+?[0-9]{2,15}$")


def set_next_action(asterisk_id: str, action: str) -> None:
    now = time.monotonic()
    for key in [k for k, (_, t) in _NEXT_ACTIONS.items() if now - t > _NEXT_TTL_SECS]:
        del _NEXT_ACTIONS[key]
    _NEXT_ACTIONS[asterisk_id] = (action, now)


def pop_next_action(asterisk_id: str) -> str:
    action, created = _NEXT_ACTIONS.pop(asterisk_id, ("hangup", 0.0))
    return action if time.monotonic() - created <= _NEXT_TTL_SECS else "hangup"


def valid_transfer_target(number: str | None) -> bool:
    return bool(number) and bool(_TRANSFER_TARGET.match(number))


class AfterSpeech(FrameProcessor):
    """Place between the TTS service and transport.output(). Once armed, it runs an action
    and ends the call after the next utterance has had time to play to the caller.

    Ending straight away makes the Asterisk connector send HANGUP while the audio is still
    queued, so the caller never hears it. The connector's own "stopped speaking" signal can
    fire before its buffer starts sending (seen when audio arrives all at once), so this
    measures the audio itself: act at first-audio time + audio length + a margin.
    """

    MARGIN_SECS = 0.5

    def __init__(self, fallback_secs: float = 20.0):
        super().__init__()
        self._fallback_secs = fallback_secs
        self._action: Callable[[], Awaitable[None]] | None = None
        self._first_audio_at: float | None = None
        self._audio_secs = 0.0
        self._task: asyncio.Task | None = None

    @property
    def armed(self) -> bool:
        return self._action is not None

    def arm(self, action: Callable[[], Awaitable[None]] | None = None) -> None:
        """Arm before pushing the sentence to speak. `action` runs before the call ends."""
        async def noop():
            return None

        self._action = action or noop
        self._first_audio_at, self._audio_secs = None, 0.0
        self._schedule(self._fallback_secs)

    def _schedule(self, delay: float) -> None:
        if self._task:
            self._task.cancel()
        self._task = asyncio.create_task(self._fire_after(delay))

    async def _fire_after(self, delay: float):
        await asyncio.sleep(max(0.0, delay))
        action, self._action = self._action, None
        if action is None:
            return
        try:
            await action()
        except Exception:  # noqa: BLE001 - still end the call
            logger.exception("After-speech action failed")
        await self.push_frame(EndWorkerFrame(reason="call finished"))

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)
        if not self.armed or direction != FrameDirection.DOWNSTREAM:
            return
        loop = asyncio.get_running_loop()
        if isinstance(frame, TTSAudioRawFrame):
            if self._first_audio_at is None:
                self._first_audio_at = loop.time()
            self._audio_secs += len(frame.audio) / (2 * frame.sample_rate * frame.num_channels)
        elif isinstance(frame, TTSStoppedFrame) and self._first_audio_at is not None:
            plays_until = self._first_audio_at + self._audio_secs + self.MARGIN_SECS
            self._schedule(plays_until - loop.time())

    async def cleanup(self):
        if self._task:
            self._task.cancel()
        await super().cleanup()


class CallControl:
    """Per-call actions shared by the AI tools and the keypad menu."""

    def __init__(self, asterisk_id: str, after_speech: AfterSpeech, state: dict):
        self.asterisk_id = asterisk_id
        self.after_speech = after_speech
        self.state = state

    @property
    def ending(self) -> bool:
        return self.after_speech.armed

    def hang_up_after_speech(self, outcome: str = "completed") -> None:
        self.state["outcome"] = self.state.get("outcome") or outcome
        self.after_speech.arm()

    def transfer_after_speech(self, number: str) -> bool:
        if not valid_transfer_target(number):
            logger.warning(f"Refusing transfer to invalid number {number!r}")
            return False

        target = phone.asterisk_target(number)   # staff softphone, or the provider's number format

        async def hand_over():
            set_next_action(self.asterisk_id, f"transfer:{target}")
            logger.info(f"Call {self.asterisk_id}: transferring to {target}")

        self.state["outcome"] = "transferred"
        self.after_speech.arm(hand_over)
        return True


INVALID_KEY_TA = "மன்னிக்கவும், அந்த எண் சரியில்லை."
HOLD_TA = "ஒரு நிமிடம், இணைக்கிறேன்."


class KeypadMenu(FrameProcessor):
    """Handles keypad presses (DTMF) using the agent's `ivr` settings. Place right after
    transport.input(). Callers can also just speak; the AI listens all the time."""

    def __init__(self, ivr: dict, control: CallControl, context: LLMContext):
        super().__init__()
        self._menu = ivr.get("menu", "")
        self._options: dict = ivr.get("options", {})
        self._control = control
        self._context = context

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if not isinstance(frame, InputDTMFFrame):
            await self.push_frame(frame, direction)
            return
        if self._control.ending:
            return
        digit = frame.button.value
        option = self._options.get(digit)
        logger.info(f"Keypad {digit} -> {option}")
        await self.broadcast_interruption()  # stop the menu if it is still playing
        if option is None:
            await self.push_frame(TTSSpeakFrame(f"{INVALID_KEY_TA} {self._menu}"))
            return
        if option.get("note"):
            self._context.add_message({"role": "system", "content": option["note"]})
        say = option.get("say")
        if option.get("transfer") and self._control.transfer_after_speech(option["transfer"]):
            say = say or HOLD_TA
        if say:
            await self.push_frame(TTSSpeakFrame(say))
