#!/usr/bin/env python3
"""CPU benchmark for a Tamil voice-call AI agent: LLM (Ollama), Tamil TTS, Tamil STT.

Usage:
  python bench.py llm  [--models qwen2.5:3b,llama3.2:3b,gemma3:4b] [--parallel 1,2,4]
  python bench.py tts  [--engines parler,mms]
  python bench.py stt  [--models small,medium] [--audio-dir recordings/]
  python bench.py all

Each run writes out/results-<timestamp>.json. Send that file back for analysis.
The `llm` command needs only the Python standard library.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import re
import statistics
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parent / "out"
RESULTS: dict = {}

# --- Test content (generic business, not clinic-specific) -------------------

TAMIL_SENTENCES = [
    "வணக்கம்! நான் உங்களுக்கு எப்படி உதவ முடியும்?",
    "நாளை காலை பத்து மணிக்கு உங்கள் முன்பதிவு உறுதி செய்யப்பட்டது.",
    "எங்கள் கடை திங்கள் முதல் சனி வரை காலை ஒன்பது மணி முதல் இரவு எட்டு மணி வரை திறந்திருக்கும்.",
]

SYSTEM_PROMPT = """You are the phone receptionist for "Sri Murugan Services", a business in Chennai.
Speak like a friendly human on a phone call.
Rules:
- Reply ONLY in Tamil. Common English words like "slot", "booking", "service" are fine.
- Keep every reply to 1-2 short sentences. Never use lists, markdown or emojis.
- If the caller wants to book, use the check_availability tool when tools are available.
- If you do not know something, offer to take a message.
Business info:
- Today is {today}.
- Open Monday to Saturday, 9:00 AM to 8:00 PM. Closed on Sunday.
- Address: 12, Gandhi Road, T. Nagar, Chennai.
- Services: home appliance repair, AC service, electrical work.
- AC service visit charge: Rs. 499. Repair estimates are free.
- Bookings are 1-hour slots from 10 AM to 6 PM."""

USER_TURNS = [
    "உங்க கடை எத்தனை மணிக்கு திறப்பீங்க? ஞாயிறு திறந்திருக்குமா?",
    "AC service-க்கு எவ்வளவு charge ஆகும்?",
    "நாளைக்கு காலையில பத்து மணிக்கு ஒரு slot book பண்ணணும்.",
]

TOOLS = [{
    "type": "function",
    "function": {
        "name": "check_availability",
        "description": "Check free booking slots for a date and time",
        "parameters": {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "Date as YYYY-MM-DD"},
                "time": {"type": "string", "description": "Time as HH:MM, 24-hour"},
            },
            "required": ["date"],
        },
    },
}]

SENTENCE_END = re.compile(r"[.!?।]\s")


def log(msg: str = "") -> None:
    print(msg, flush=True)


def median(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.median(xs), 3) if xs else None


def messages_for(turn: str) -> list:
    system = SYSTEM_PROMPT.format(today=dt.date.today().isoformat())
    return [{"role": "system", "content": system}, {"role": "user", "content": turn}]


# --- LLM (Ollama) ------------------------------------------------------------

def ollama_post(base: str, path: str, payload: dict, timeout: int = 900):
    req = urllib.request.Request(
        base.rstrip("/") + path,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        raise RuntimeError(f"HTTP {e.code}: {body}") from None


def ollama_models(base: str) -> list:
    with urllib.request.urlopen(base.rstrip("/") + "/api/tags", timeout=10) as r:
        return [m["name"] for m in json.load(r).get("models", [])]


def chat_stream(base: str, model: str, turn: str, num_ctx: int) -> dict:
    payload = {
        "model": model,
        "messages": messages_for(turn),
        "stream": True,
        "keep_alive": "30m",
        "options": {"temperature": 0.3, "num_ctx": num_ctx, "num_predict": 120},
    }
    t0 = time.perf_counter()
    ttft = first_sentence = None
    text, final = "", {}
    with ollama_post(base, "/api/chat", payload) as resp:
        for line in resp:
            if not line.strip():
                continue
            chunk = json.loads(line)
            if "error" in chunk:
                raise RuntimeError(chunk["error"])
            piece = chunk.get("message", {}).get("content", "")
            if piece:
                now = time.perf_counter() - t0
                if ttft is None:
                    ttft = now
                text += piece
                if first_sentence is None and SENTENCE_END.search(text):
                    first_sentence = now
            if chunk.get("done"):
                final = chunk
                break
    total = time.perf_counter() - t0
    eval_s = final.get("eval_duration", 0) / 1e9
    return {
        "ttft_s": round(ttft, 3) if ttft is not None else None,
        "first_sentence_s": round(first_sentence if first_sentence is not None else total, 3),
        "total_s": round(total, 3),
        "prompt_tokens": final.get("prompt_eval_count", 0),
        "prompt_eval_s": round(final.get("prompt_eval_duration", 0) / 1e9, 3),
        "output_tokens": final.get("eval_count", 0),
        "tokens_per_s": round(final.get("eval_count", 0) / eval_s, 1) if eval_s else None,
        "reply": text.strip(),
    }


def tool_test(base: str, model: str, num_ctx: int) -> dict:
    payload = {
        "model": model,
        "messages": messages_for(USER_TURNS[2]),
        "tools": TOOLS,
        "stream": False,
        "keep_alive": "30m",
        "options": {"temperature": 0.0, "num_ctx": num_ctx},
    }
    t0 = time.perf_counter()
    try:
        with ollama_post(base, "/api/chat", payload) as resp:
            data = json.load(resp)
    except RuntimeError as e:
        return {"supported": False, "error": str(e)[:200]}
    calls = data.get("message", {}).get("tool_calls") or []
    return {
        "supported": True,
        "latency_s": round(time.perf_counter() - t0, 3),
        "called_tool": bool(calls),
        "calls": [c.get("function", {}) for c in calls],
        "reply": data.get("message", {}).get("content", "").strip(),
    }


def run_parallel(base: str, model: str, n: int, num_ctx: int) -> dict:
    results: list = [None] * n
    errors: list = []

    def worker(i: int) -> None:
        try:
            results[i] = chat_stream(base, model, USER_TURNS[i % len(USER_TURNS)], num_ctx)
        except Exception as e:  # noqa: BLE001 - report every failure
            errors.append(str(e)[:200])

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ok = [r for r in results if r]
    return {
        "parallel": n,
        "ok": len(ok),
        "errors": errors,
        "median_ttft_s": median([r["ttft_s"] for r in ok]),
        "median_first_sentence_s": median([r["first_sentence_s"] for r in ok]),
        "worst_first_sentence_s": max((r["first_sentence_s"] for r in ok), default=None),
        "median_tokens_per_s_each": median([r["tokens_per_s"] for r in ok]),
    }


def bench_llm(args) -> None:
    log("\n=== LLM (Ollama) ===")
    try:
        available = ollama_models(args.ollama)
    except Exception as e:  # noqa: BLE001
        log(f"Cannot reach Ollama at {args.ollama}: {e}\nStart it with: ollama serve")
        RESULTS["llm"] = {"error": str(e)}
        return
    out = {}
    for model in args.llm_models:
        if model not in available and f"{model}:latest" not in available:
            log(f"[{model}] not pulled. Run: ollama pull {model}")
            out[model] = {"error": "not pulled"}
            continue
        log(f"\n[{model}] loading (warm-up)...")
        try:
            t0 = time.perf_counter()
            chat_stream(args.ollama, model, "வணக்கம்", args.num_ctx)
            load_s = round(time.perf_counter() - t0, 2)
            runs = []
            for r in range(args.runs):
                for turn in USER_TURNS:
                    res = chat_stream(args.ollama, model, turn, args.num_ctx)
                    res["turn"] = turn
                    runs.append(res)
                    if r == 0:
                        log(f"  Q: {turn}\n  A: {res['reply']}\n"
                            f"     first token {res['ttft_s']}s, first sentence "
                            f"{res['first_sentence_s']}s, {res['tokens_per_s']} tok/s")
            tool = tool_test(args.ollama, model, args.num_ctx)
            log(f"  tool call test: {json.dumps(tool, ensure_ascii=False)}")
            par = []
            for n in args.parallel:
                if n <= 1:
                    continue
                p = run_parallel(args.ollama, model, n, args.num_ctx)
                par.append(p)
                log(f"  {n} calls at once: median first sentence "
                    f"{p['median_first_sentence_s']}s, worst {p['worst_first_sentence_s']}s, "
                    f"{p['median_tokens_per_s_each']} tok/s each, errors {len(p['errors'])}")
            out[model] = {
                "warmup_s": load_s,
                "median_ttft_s": median([x["ttft_s"] for x in runs]),
                "median_first_sentence_s": median([x["first_sentence_s"] for x in runs]),
                "median_tokens_per_s": median([x["tokens_per_s"] for x in runs]),
                "median_prompt_eval_s": median([x["prompt_eval_s"] for x in runs]),
                "runs": runs,
                "tool_test": tool,
                "parallel": par,
            }
            log(f"  => median first sentence {out[model]['median_first_sentence_s']}s, "
                f"{out[model]['median_tokens_per_s']} tok/s")
        except Exception as e:  # noqa: BLE001
            log(f"  FAILED: {e}")
            out[model] = {"error": str(e)[:300]}
    RESULTS["llm"] = out


# --- TTS ---------------------------------------------------------------------

def tts_parler(threads: int):
    import torch
    from parler_tts import ParlerTTSForConditionalGeneration
    from transformers import AutoTokenizer

    torch.set_num_threads(threads)
    name = "ai4bharat/indic-parler-tts"
    model = ParlerTTSForConditionalGeneration.from_pretrained(name).to("cpu").eval()
    tok = AutoTokenizer.from_pretrained(name)
    desc_tok = AutoTokenizer.from_pretrained(model.config.text_encoder._name_or_path)
    desc = desc_tok(
        "A female speaker delivers clear, friendly, moderately paced speech "
        "with a close recording and no background noise.",
        return_tensors="pt",
    )

    def synth(text: str):
        p = tok(text, return_tensors="pt")
        with torch.inference_mode():
            gen = model.generate(
                input_ids=desc.input_ids,
                attention_mask=desc.attention_mask,
                prompt_input_ids=p.input_ids,
                prompt_attention_mask=p.attention_mask,
            )
        return gen.cpu().numpy().squeeze().astype("float32")

    return model.config.sampling_rate, synth, "check model card license"


def tts_mms(threads: int):
    import torch
    from transformers import AutoTokenizer, VitsModel

    torch.set_num_threads(threads)
    name = "facebook/mms-tts-tam"
    model = VitsModel.from_pretrained(name).eval()
    tok = AutoTokenizer.from_pretrained(name)
    if getattr(tok, "is_uroman", False):
        log("  warning: this checkpoint expects uroman-romanized input; quality unreliable")

    def synth(text: str):
        inputs = tok(text, return_tensors="pt")
        with torch.inference_mode():
            wav = model(**inputs).waveform
        return wav[0].cpu().numpy().astype("float32")

    return model.config.sampling_rate, synth, "CC-BY-NC 4.0: speed baseline only, NOT for commercial use"


TTS_ENGINES = {"parler": tts_parler, "mms": tts_mms}


def bench_tts(args) -> None:
    log("\n=== TTS (Tamil) ===")
    import soundfile as sf

    OUT.mkdir(exist_ok=True)
    manifest_path = OUT / "tts_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    out = {}
    for engine in args.engines:
        log(f"\n[{engine}] loading...")
        try:
            t0 = time.perf_counter()
            sr, synth, license_note = TTS_ENGINES[engine](args.threads)
            load_s = round(time.perf_counter() - t0, 2)
            synth("வணக்கம்")  # warm-up
            rows = []
            for i, text in enumerate(TAMIL_SENTENCES):
                t0 = time.perf_counter()
                wav = synth(text)
                took = time.perf_counter() - t0
                dur = len(wav) / sr
                fname = f"tts_{engine}_{i}.wav"
                sf.write(str(OUT / fname), wav, sr)
                manifest[fname] = text
                rows.append({"sentence": i, "synth_s": round(took, 3),
                             "audio_s": round(dur, 2), "rtf": round(took / dur, 2) if dur else None})
                log(f"  sentence {i}: {took:.2f}s to make {dur:.2f}s of audio "
                    f"(RTF {took / dur:.2f}) -> out/{fname}")
            out[engine] = {"load_s": load_s, "sample_rate": sr, "license": license_note,
                           "first_sentence_synth_s": rows[0]["synth_s"],
                           "median_rtf": median([r["rtf"] for r in rows]), "rows": rows}
            log(f"  license: {license_note}")
        except Exception as e:  # noqa: BLE001
            log(f"  FAILED: {str(e).splitlines()[0]}")
            if "gated" in str(e) or "401" in str(e):
                log("  -> Accept the model's terms on its Hugging Face page, then run "
                    "`hf auth login` (or `huggingface-cli login`) and retry.")
            out[engine] = {"error": str(e)[:300]}
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    RESULTS["tts"] = out


# --- STT ---------------------------------------------------------------------

def load_audio_16k(path: Path, phone: bool):
    from math import gcd

    import soundfile as sf
    from scipy.signal import resample_poly

    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    data = data.mean(axis=1)

    def resample(x, src: int, dst: int):
        g = gcd(src, dst)
        return resample_poly(x, dst // g, src // g).astype("float32")

    if phone and sr > 8000:  # simulate an 8 kHz phone line
        data, sr = resample(data, sr, 8000), 8000
    if sr != 16000:
        data = resample(data, sr, 16000)
    return data


def cer(ref: str, hyp: str) -> float:
    # Drop only spaces/punctuation/symbols. Keep Tamil vowel signs and pulli (Unicode
    # categories Mn/Mc), which a regex \W would wrongly strip.
    def norm(s: str) -> str:
        return "".join(c for c in unicodedata.normalize("NFC", s)
                       if unicodedata.category(c)[0] not in "PZSC")

    r, h = norm(ref), norm(hyp)
    if not r:
        return 0.0
    prev = list(range(len(h) + 1))
    for i, rc in enumerate(r, 1):
        cur = [i]
        for j, hc in enumerate(h, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (rc != hc)))
        prev = cur
    return round(prev[-1] / len(r), 3)


def stt_inputs(args) -> list:
    if args.audio_dir:
        files = sorted(p for p in Path(args.audio_dir).iterdir()
                       if p.suffix.lower() in {".wav", ".flac", ".ogg", ".mp3"})
        items = []
        for p in files:
            ref = p.with_suffix(".txt")
            items.append((p, ref.read_text(encoding="utf-8").strip() if ref.exists() else None))
        return items
    manifest_path = OUT / "tts_manifest.json"
    if not manifest_path.exists():
        return []
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    return [(OUT / f, text) for f, text in manifest.items() if (OUT / f).exists()]


def bench_stt(args) -> None:
    log("\n=== STT (Tamil) ===")
    import numpy as np
    from faster_whisper import WhisperModel

    items = stt_inputs(args)
    if not items:
        log("No audio. Run `python bench.py tts` first, or pass --audio-dir with Tamil recordings.")
        RESULTS["stt"] = {"error": "no audio"}
        return
    log(f"{len(items)} clips, phone-line simulation {'ON' if args.phone else 'OFF'}")
    out = {}
    for size in args.stt_models:
        log(f"\n[whisper {size}] loading...")
        try:
            t0 = time.perf_counter()
            model = WhisperModel(size, device="cpu", compute_type="int8", cpu_threads=args.threads)
            load_s = round(time.perf_counter() - t0, 2)
            list(model.transcribe(np.zeros(16000, dtype="float32"), language="ta", beam_size=1)[0])
            rows = []
            for path, ref in items:
                audio = load_audio_16k(path, args.phone)
                t0 = time.perf_counter()
                segs, _ = model.transcribe(audio, language="ta", beam_size=1,
                                           vad_filter=False, condition_on_previous_text=False)
                text = "".join(s.text for s in segs).strip()
                took = time.perf_counter() - t0
                dur = len(audio) / 16000
                row = {"file": path.name, "audio_s": round(dur, 2), "stt_s": round(took, 3),
                       "rtf": round(took / dur, 2) if dur else None, "text": text,
                       "cer": cer(ref, text) if ref else None}
                rows.append(row)
                log(f"  {path.name}: {took:.2f}s for {dur:.2f}s audio, CER {row['cer']}\n"
                    f"    heard: {text}")
            out[size] = {"load_s": load_s, "median_stt_s": median([r["stt_s"] for r in rows]),
                         "median_rtf": median([r["rtf"] for r in rows]),
                         "median_cer": median([r["cer"] for r in rows]), "rows": rows}
        except Exception as e:  # noqa: BLE001
            log(f"  FAILED: {e}")
            out[size] = {"error": str(e)[:300]}
    RESULTS["stt"] = out


# --- Summary -----------------------------------------------------------------

def best(section: str, key: str):
    entries = {k: v[key] for k, v in RESULTS.get(section, {}).items()
               if isinstance(v, dict) and v.get(key) is not None}
    if not entries:
        return None, None
    name = min(entries, key=entries.get)
    return name, entries[name]


def summary() -> None:
    log("\n=== Estimated time from caller stops talking to agent starts speaking ===")
    stt = best("stt", "median_stt_s")
    llm = best("llm", "median_first_sentence_s")
    tts = best("tts", "first_sentence_synth_s")
    for label, (name, val) in (("STT", stt), ("LLM first sentence", llm), ("TTS first sentence", tts)):
        log(f"  {label:<20} {name or '-':<22} {val if val is not None else 'not measured'}"
            f"{'s' if val is not None else ''}")
    parts = [v for _, v in (stt, llm, tts) if v is not None]
    if len(parts) == 3:
        total = round(sum(parts) + 0.3, 2)  # + ~0.3s end-of-speech detection
        verdict = ("good for live calls" if total <= 1.5 else
                   "OK for a pilot" if total <= 3 else "too slow for live calls")
        log(f"  TOTAL (+0.3s silence detection) ~ {total}s -> {verdict}")
        RESULTS["estimate"] = {"stt": stt, "llm": llm, "tts": tts, "total_s": total, "verdict": verdict}
    log("  Note: each part was measured alone; with STT, LLM and TTS sharing the CPU "
        "during a real call, expect somewhat higher numbers.")


def machine_info() -> dict:
    info = {"cpus": os.cpu_count(), "platform": platform.platform(),
            "python": sys.version.split()[0], "time": dt.datetime.now().isoformat(timespec="seconds")}
    meminfo = Path("/proc/meminfo")
    if meminfo.exists():
        m = re.search(r"MemTotal:\s+(\d+)", meminfo.read_text())
        if m:
            info["ram_gb"] = round(int(m.group(1)) / 1024 / 1024, 1)
    return info


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["llm", "tts", "stt", "all"])
    ap.add_argument("--ollama", default=os.environ.get("OLLAMA_HOST_URL", "http://localhost:11434"))
    ap.add_argument("--llm-models", default="qwen2.5:3b,llama3.2:3b,gemma3:4b")
    ap.add_argument("--runs", type=int, default=3, help="repeats of each test question")
    ap.add_argument("--parallel", default="1,2,4", help="simultaneous-call levels to test")
    ap.add_argument("--num-ctx", type=int, default=2048)
    ap.add_argument("--engines", default="parler,mms", help="TTS engines: parler, mms")
    ap.add_argument("--stt-models", default="small,medium")
    ap.add_argument("--audio-dir", help="folder of Tamil recordings (+ optional same-name .txt transcript)")
    ap.add_argument("--no-phone", dest="phone", action="store_false",
                    help="do not simulate 8 kHz phone audio for STT")
    ap.add_argument("--threads", type=int, default=os.cpu_count() or 4)
    args = ap.parse_args()
    args.llm_models = [m.strip() for m in args.llm_models.split(",") if m.strip()]
    args.engines = [e.strip() for e in args.engines.split(",") if e.strip()]
    args.stt_models = [m.strip() for m in args.stt_models.split(",") if m.strip()]
    args.parallel = [int(x) for x in args.parallel.split(",") if x.strip()]
    for e in args.engines:
        if e not in TTS_ENGINES:
            ap.error(f"unknown TTS engine {e!r}; choose from {', '.join(TTS_ENGINES)}")

    RESULTS["machine"] = machine_info()
    RESULTS["args"] = {k: v for k, v in vars(args).items()}
    log(f"Machine: {json.dumps(RESULTS['machine'])}")

    if args.what in ("llm", "all"):
        bench_llm(args)
    if args.what in ("tts", "all"):
        bench_tts(args)
    if args.what in ("stt", "all"):
        bench_stt(args)
    summary()

    OUT.mkdir(exist_ok=True)
    path = OUT / f"results-{dt.datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps(RESULTS, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"\nSaved {path}")


if __name__ == "__main__":
    main()
