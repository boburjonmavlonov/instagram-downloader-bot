FROM python:3.11-slim

WORKDIR /app

# ffmpeg, ffprobe va curl o'rnatish (video o'lchamlari, audio konvertatsiya va thumbnail uchun)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    curl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# bgutil-pot PO-token server (YouTube bot tekshiruvidan o'tish uchun)
RUN ARCH=$(uname -m) && \
    if [ "$ARCH" = "aarch64" ]; then POT_BIN="bgutil-pot-linux-aarch64"; else POT_BIN="bgutil-pot-linux-x86_64"; fi && \
    curl -fsSL "https://github.com/jim60105/bgutil-ytdlp-pot-provider-rs/releases/download/v0.8.1/${POT_BIN}" -o /usr/local/bin/bgutil-pot && \
    chmod +x /usr/local/bin/bgutil-pot

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && \
    pip install --no-cache-dir --upgrade "yt-dlp[default,curl-cffi,deno]>=2026.1.1" bgutil-ytdlp-pot-provider

COPY . .

CMD ["python", "main.py"]
