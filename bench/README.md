# Voice agent CPU benchmark

Measures, on the server itself, how fast each part of a Tamil phone-call agent runs on CPU:

| Part | Engines tested |
|---|---|
| LLM | Ollama models (default `qwen2.5:3b`, `llama3.2:3b`, `gemma3:4b`): time to first sentence, tokens/s, tool calling, 1/2/4 calls at once |
| Text-to-speech (Tamil) | `parler` = AI4Bharat Indic Parler-TTS, `mms` = Meta MMS (speed baseline only, non-commercial licence) |
| Speech-to-text (Tamil) | faster-whisper `small`, `medium` (int8), on audio squeezed to 8 kHz like a phone line |

At the end it prints an estimate of the pause between the caller finishing and the agent starting to reply, and saves `out/results-<time>.json`.

## 1. Install (Linux server, about 15 GB disk)

```bash
cd bench
python3 -m venv .venv && . .venv/bin/activate
pip install --upgrade pip
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt
```

If `soundfile` fails to load, install the system library: `sudo apt-get install -y libsndfile1`.

**Ollama:**

```bash
curl -fsSL https://ollama.com/install.sh | sh
OLLAMA_NUM_PARALLEL=4 ollama serve &      # skip if it already runs as a service
ollama pull qwen2.5:3b
ollama pull llama3.2:3b
ollama pull gemma3:4b
```

If Ollama already runs as a systemd service, set `OLLAMA_NUM_PARALLEL=4` in its service environment and restart it. Otherwise the "4 calls at once" test just queues.

**Indic Parler-TTS** may require accepting its terms on its Hugging Face page first. If the download fails with 401/403, accept the terms on huggingface.co/ai4bharat/indic-parler-tts and log in with `hf auth login` (older versions: `huggingface-cli login`).

## 2. Run

```bash
python bench.py all          # everything, roughly 20-40 minutes including downloads
```

Or one part at a time:

```bash
python bench.py llm
python bench.py tts                    # writes Tamil test clips to out/
python bench.py stt                    # transcribes the clips from the tts step
python bench.py stt --audio-dir my_recordings/   # better: real Tamil phone recordings
```

Real recordings give much more honest speech-to-text results than synthetic clips. Put a few 3-10 second Tamil `.wav` files in a folder. For each one, you can add a `.txt` file with the same name holding what was actually said. The script then scores accuracy (CER = character error rate, lower is better).

Useful options: `--llm-models qwen2.5:7b`, `--stt-models small,medium,large-v3-turbo`, `--engines mms`, `--threads 24`, `--no-phone`.

## 3. Send back

Send the `out/results-*.json` file. It contains timings, the Tamil replies and transcripts (so their quality can be judged, not just speed), and the machine's CPU and RAM.

## What the numbers mean

- **first sentence (LLM):** when the agent can start speaking. This matters more than total reply time.
- **RTF (real-time factor):** processing time ÷ audio length. Below 1.0 is faster than real time. For live calls you want TTS RTF well below 1.
- **Total estimate:** under 1.5 s is good for live calls, up to 3 s is OK for a pilot, above that is too slow.
- Each part is measured on its own. In a real call they share the CPU, so expect somewhat higher numbers.
