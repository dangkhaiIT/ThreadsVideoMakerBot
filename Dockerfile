FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    THREADS_GUI_HOST=0.0.0.0 \
    THREADS_GUI_PORT=4500 \
    THREADS_NO_BROWSER=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    fonts-noto-core \
    fonts-dejavu-core \
    curl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir playwright edge-tts requests pillow yt-dlp \
    && playwright install chromium \
    && playwright install-deps chromium || true

COPY . .

RUN mkdir -p results/threads assets/temp assets/backgrounds/video assets/backgrounds/audio video_creation/data

EXPOSE 4500

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:4500/health || exit 1

CMD ["python", "threads_gui.py", "--host", "0.0.0.0", "--port", "4500", "--no-browser"]
