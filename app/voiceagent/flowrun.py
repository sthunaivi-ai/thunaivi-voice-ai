"""Runs a call flow (see flow.py) during a live call.

Three small processors share one FlowRunner:
    transport.input() -> FlowKeys -> STT -> FlowGate -> user aggregator -> LLM -> TTS -> SpeechClock -> ...

- FlowKeys starts the flow when the audio is ready and catches keypad presses.
- FlowGate holds back what the caller says while the flow is in charge, so the AI does not
  answer menus; it speaks the flow's sentences.
- SpeechClock tells the flow when a sentence has finished playing.

When the flow reaches an "AI assistant" block, the gate opens and the call continues like a
normal AI call, with the block's goal and everything the caller answered so far.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import re
from zoneinfo import ZoneInfo

from loguru import logger
from pipecat.frames.frames import (
    Frame,
    InputDTMFFrame,
    InputTransportMessageFrame,
    InterimTranscriptionFrame,
    InterruptionFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSSpeakFrame,
    TTSStoppedFrame,
)
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from .booking import WEEKDAY_KEYS
from .callcontrol import CallControl
from .flow import GOODBYE_TA, HELP_TA, HOLD_TA, NOT_HEARD_TA, parse_span_list

MENU_WAIT_SECS = 7          # after the menu has played
ANSWER_WAIT_SECS = 12       # after a question has played
DIGIT_GAP_SECS = 4          # typed answers end with # or a pause
MAX_STEPS = 40              # guards against a flow that loops forever

# Spoken numbers, so callers can say "ரெண்டு" instead of pressing 2.
_NUMBER_WORDS = {
    "1": ["ஒன்று", "ஒண்ணு", "ஒன்னு", "one"], "2": ["இரண்டு", "ரெண்டு", "இரெண்டு", "two"],
    "3": ["மூன்று", "மூணு", "three"], "4": ["நான்கு", "நாலு", "four"], "5": ["ஐந்து", "அஞ்சு", "five"],
    "6": ["ஆறு", "six"], "7": ["ஏழு", "seven"], "8": ["எட்டு", "eight"], "9": ["ஒன்பது", "nine"],
    "0": ["பூஜ்ஜியம்", "பூஜ்யம்", "சைபர்", "zero"],
}


def spoken_choice(text: str, keys: dict[str, str]) -> str | None:
    """Which menu key the caller said: a digit, a number word, or the option's name."""
    low = text.lower()
    found = {d for d in re.findall(r"\d", low) if d in keys}
    words = set(re.findall(r"[\w஀-௿]+", low))
    found |= {k for k, names in _NUMBER_WORDS.items() if k in keys and words & set(names)}
    found |= {k for k, label in keys.items() if label and label.lower() in low}
    return found.pop() if len(found) == 1 else None


def is_open(hours: dict[str, str], now: dt.datetime) -> bool:
    spans = parse_span_list(hours.get(WEEKDAY_KEYS[now.weekday()], "")) or []
    hhmm = now.strftime("%H:%M")
    return any(a <= hhmm < b for a, b in spans)


class SpeechClock(FrameProcessor):
    """After the TTS: knows when the sentence being spoken has finished playing to the caller."""

    MARGIN_SECS = 0.4

    def __init__(self, on_media_start=None, on_interrupted=None):
        super().__init__()
        self._on_media_start, self._on_interrupted = on_media_start, on_interrupted
        self._done = asyncio.Event()
        self._first: float | None = None
        self._secs = 0.0
        self._timer: asyncio.Task | None = None

    def expect(self) -> None:
        self._done = asyncio.Event()
        self._first, self._secs = None, 0.0

    async def wait(self, fallback: float) -> None:
        try:
            await asyncio.wait_for(self._done.wait(), fallback)
        except asyncio.TimeoutError:
            pass

    def _finish_at(self, when: float) -> None:
        if self._timer:
            self._timer.cancel()
        done = self._done

        async def fire():
            await asyncio.sleep(max(0.0, when - asyncio.get_running_loop().time()))
            done.set()
        self._timer = asyncio.create_task(fire())

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)
        loop = asyncio.get_running_loop()
        if isinstance(frame, TTSAudioRawFrame):
            if self._first is None:
                self._first = loop.time()
            self._secs += len(frame.audio) / (2 * frame.sample_rate * frame.num_channels)
        elif isinstance(frame, TTSStoppedFrame) and self._first is not None:
            self._finish_at(self._first + self._secs + self.MARGIN_SECS)
        elif isinstance(frame, InterruptionFrame):
            self._done.set()             # the caller cut in: the sentence is over
            if self._on_interrupted:
                self._on_interrupted()
        elif (self._on_media_start and isinstance(frame, InputTransportMessageFrame)
              and isinstance(frame.message, dict) and frame.message.get("event") == "MEDIA_START"):
            # Start the flow only once MEDIA_START has gone past the TTS: the output side sets up
            # its audio sender on this frame, so anything spoken before it would be lost.
            self._on_media_start()

    async def cleanup(self):
        if self._timer:
            self._timer.cancel()
        await super().cleanup()


class FlowKeys(FrameProcessor):
    def __init__(self, runner: "FlowRunner"):
        super().__init__()
        self._runner = runner

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, InputDTMFFrame):
            if self._runner.mode == "flow":
                # Stop the menu if it is still playing. The key is handed over only once that stop
                # signal has passed the TTS, or it could cut off the reply to the key.
                self._runner.key_pressed(frame.button.value)
                await self.broadcast_interruption()
            return
        await self.push_frame(frame, direction)


class FlowGate(FrameProcessor):
    def __init__(self, runner: "FlowRunner"):
        super().__init__()
        self._runner = runner

    async def say(self, text: str) -> None:
        await self.push_frame(TTSSpeakFrame(text))

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if self._runner.mode != "ai" and isinstance(frame, (TranscriptionFrame, InterimTranscriptionFrame)):
            if isinstance(frame, TranscriptionFrame) and self._runner.mode == "flow" and frame.text.strip():
                self._runner.events.put_nowait(("text", frame.text.strip()))
            return
        await self.push_frame(frame, direction)


class FlowRunner:
    def __init__(self, flow: dict, control: CallControl, context: LLMContext, tz: ZoneInfo,
                 holiday: bool = False):
        self.nodes = {n["id"]: n for n in flow["nodes"]}
        self.next = {(link["from"], link["port"]): link["to"] for link in flow["links"]}
        self.control, self.context, self.tz = control, context, tz
        self.holiday = holiday                 # today is one of the business's closed days
        self.mode = "flow"                     # flow -> ai, or flow -> ended
        self.events: asyncio.Queue[tuple[str, str]] = asyncio.Queue()
        self.answers: list[dict] = []
        self.keys, self.gate = FlowKeys(self), FlowGate(self)
        self.clock = SpeechClock(on_media_start=self.start, on_interrupted=self._release_keys)
        self._task: asyncio.Task | None = None
        self._held_keys: list[str] = []
        self._release_timer: asyncio.TimerHandle | None = None

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    def stop(self) -> None:
        if self._task:
            self._task.cancel()
        if self._release_timer:
            self._release_timer.cancel()

    def key_pressed(self, digit: str) -> None:
        self._held_keys.append(digit)
        if self._release_timer is None:      # safety net in case the stop signal never arrives
            self._release_timer = asyncio.get_running_loop().call_later(1.0, self._release_keys)

    def _release_keys(self) -> None:
        if self._release_timer:
            self._release_timer.cancel()
            self._release_timer = None
        for digit in self._held_keys:
            self.events.put_nowait(("key", digit))
        self._held_keys.clear()

    # ---- helpers ----
    async def _say(self, text: str) -> None:
        self.clock.expect()
        await self.gate.say(text)
        await self.clock.wait(fallback=8 + len(text) * 0.12)

    def _clear_events(self) -> None:
        while not self.events.empty():
            self.events.get_nowait()

    async def _event(self, timeout: float) -> tuple[str, str] | None:
        try:
            return await asyncio.wait_for(self.events.get(), timeout)
        except asyncio.TimeoutError:
            return None

    def _note(self, role: str, text: str) -> None:
        self.context.add_message({"role": role, "content": text})

    # ---- blocks ----
    async def _menu(self, node: dict) -> str:
        keys = node.get("keys", {})
        for attempt in range(2):
            self._clear_events()
            await self._say(node["text"])
            event = await self._event(MENU_WAIT_SECS)
            if event is None:
                choice = None
            elif event[0] == "key":
                choice = event[1] if event[1] in keys else None
            else:
                choice = spoken_choice(event[1], keys)
            if choice:
                self._note("user", f"(pressed {choice}: {keys[choice]})" if event[0] == "key" else event[1])
                logger.info(f"Flow menu: {choice} ({keys[choice]})")
                self.answers.append({"label": node.get("label") or "Choice", "answer": keys[choice]})
                return choice
            if attempt == 0:
                await self._say(NOT_HEARD_TA)
        self.answers.append({"label": node.get("label") or "Choice", "answer": "No key pressed"})
        return "none"

    async def _ask(self, node: dict) -> None:
        self._clear_events()
        await self._say(node["text"])
        answer, digits = None, ""
        event = await self._event(ANSWER_WAIT_SECS)
        while event is not None and event[0] == "key":     # typed answer, e.g. an account number
            if event[1] == "#":
                break
            digits += event[1]
            event = await self._event(DIGIT_GAP_SECS)
        if digits:
            answer = digits
        elif event is not None and event[0] == "text":
            answer = event[1]
        self.answers.append({"label": node.get("label") or "Answer", "answer": answer or ""})
        if answer:
            self._note("user", answer)

    async def _hand_to_ai(self, node: dict | None) -> None:
        goal = (node or {}).get("goal") or "Help the caller."
        known = "; ".join(f"{a['label']}: {a['answer']}" for a in self.answers if a["answer"])
        self._note("system", "This call went through the business's call flow first. "
                   + (f"Answers so far: {known}. " if known else "") + f"From now on: {goal}")
        self.mode = "ai"
        await self.gate.say((node or {}).get("text") or HELP_TA)

    async def _run(self) -> None:
        try:
            nid = self.next.get((next(i for i, n in self.nodes.items() if n["type"] == "start"), "next"))
            for _ in range(MAX_STEPS):
                node = self.nodes.get(nid) if nid else None
                if node is None:
                    break                                   # no arrow: the AI takes over
                t = node["type"]
                logger.info(f"Flow block {nid} ({t})")
                if t == "say":
                    await self._say(node["text"])
                    nid = self.next.get((nid, "next"))
                elif t == "ask":
                    await self._ask(node)
                    nid = self.next.get((nid, "next"))
                elif t == "menu":
                    nid = self.next.get((nid, await self._menu(node)))
                elif t == "hours":
                    open_now = not self.holiday and is_open(node.get("hours", {}), dt.datetime.now(self.tz))
                    nid = self.next.get((nid, "open" if open_now else "closed"))
                elif t == "ai":
                    await self._hand_to_ai(node)
                    return
                elif t == "transfer":
                    if self.control.transfer_after_speech(node.get("number", "")):
                        self.mode = "ended"
                        await self.gate.say(node.get("text") or HOLD_TA)
                        return
                    break
                elif t == "hangup":
                    self.mode = "ended"
                    self.control.hang_up_after_speech("completed")
                    await self.gate.say(node.get("text") or GOODBYE_TA)
                    return
                else:
                    nid = self.next.get((nid, "next"))
            else:
                logger.warning("Flow went round too many times; the AI takes over")
            await self._hand_to_ai(None)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - never leave the caller in silence
            logger.exception("Flow failed; the AI takes over")
            if self.mode == "flow":
                await self._hand_to_ai(None)

