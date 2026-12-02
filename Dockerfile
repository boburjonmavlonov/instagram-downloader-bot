FROM python:3.11-slim

WORKDIR /app

# ffmpeg va ffprobe o'rnatish (video o'lchamlari, audio konvertatsiya va thumbnail uchun)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && \
    pip install --no-cache-dir --upgrade "yt-dlp[default,curl-cffi,deno]>=2026.1.1"

COPY . .

CMD ["python", "main.py"]
