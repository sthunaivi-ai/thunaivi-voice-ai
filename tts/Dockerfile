# Tamil text-to-speech server (Piper, runs well on CPU).
# Voice: ta_IN-google-medium, 40 speakers, trained on OpenSLR 65 (CC-BY-SA 4.0).
# Piper is GPL-3.0; it runs as its own server so the call app is not linked to it.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN pip install "piper-tts[http]==1.9.0"

WORKDIR /voices
ARG VOICE=ta_IN-google-medium
RUN python -m piper_tts.download_voices ${VOICE} --data-dir /voices

ENV VOICE=${VOICE}
EXPOSE 5000
CMD ["sh", "-c", "python -m piper_tts.http_server -m ${VOICE} --data-dir /voices --host 0.0.0.0 --port 5000"]
