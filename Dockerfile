FROM python:3.11-slim

WORKDIR /app

# ffmpeg va ffprobe o'rnatish (video o'lchamlarini to'g'ri aniqlash uchun)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["python", "main.py"]
