FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY voiceagent ./voiceagent

EXPOSE 7860
# Localhost only: the app runs on the server's network (see docker-compose.yml).
CMD ["uvicorn", "voiceagent.main:app", "--host", "127.0.0.1", "--port", "7860"]
