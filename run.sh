#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null; then
    echo "[ОШИБКА] Python 3 не установлен"
    exit 1
fi

if [ ! -d "venv" ]; then
    echo "Первый запуск: создание окружения..."
    python3 -m venv venv
    ./venv/bin/pip install --upgrade pip
    ./venv/bin/pip install -r requirements.txt
fi

echo "Запуск SpecMatch на http://127.0.0.1:5000"
./venv/bin/python app.py
