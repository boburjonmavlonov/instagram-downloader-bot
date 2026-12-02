#!/usr/bin/env bash

# macOS uchun developer muhiti
export DEVELOPER_DIR=/Library/Developer/CommandLineTools

# Loyiha papkasiga o'tish
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" >/dev/null 2>&1 && pwd)"
cd "$DIR"

# Agar virtual muhit mavjud bo'lmasa, yaratish
if [ ! -d "venv" ]; then
    echo "Virtual muhit yaratilmoqda..."
    python3 -m venv venv
    ./venv/bin/pip install --upgrade pip
    ./venv/bin/pip install -r requirements.txt
fi

# .env tekshirish
if [ ! -f ".env" ]; then
    cp .env.example .env
    echo "⚠️ .env fayli yaratildi. Iltimos, unga @BotFather dan olingan BOT_TOKEN ni kiriting!"
    exit 1
fi

echo "🚀 Instagram Downloader Telegram Bot ishga tushirilmoqda..."
./venv/bin/python3 main.py
