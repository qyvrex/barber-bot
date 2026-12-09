#!/usr/bin/env bash
# Установка и обновление бота на VPS (Ubuntu/Debian). Запускать от root:
#   bash deploy/install.sh
# Первый запуск создаёт .env. Повторный — подтягивает код из GitHub и перезапускает контейнер.
# База записей лежит в $APP_DIR/data и переживает обновления.
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/barber-bot}"
REPO_URL="${REPO_URL:-https://github.com/qyvrex/barber-bot.git}"
NAME="barber-bot"

if ! command -v docker >/dev/null 2>&1; then
  echo "Ставлю Docker..."
  apt-get update -q
  apt-get install -y -q docker.io git
  systemctl enable --now docker
fi
command -v git >/dev/null 2>&1 || apt-get install -y -q git

if [ -d "$APP_DIR/.git" ]; then
  git -C "$APP_DIR" pull --ff-only
else
  git clone "$REPO_URL" "$APP_DIR"
fi
cd "$APP_DIR"
mkdir -p data

if [ ! -f .env ]; then
  cp .env.example .env
  chmod 600 .env
  echo "Создал $APP_DIR/.env. Впиши BOT_TOKEN и ADMIN_IDS (nano $APP_DIR/.env) и запусти скрипт ещё раз."
  exit 1
fi

docker build -q -t "$NAME" .
docker rm -f "$NAME" >/dev/null 2>&1 || true
# --network host: боту нужен только исходящий доступ к api.telegram.org,
# так Docker не трогает сеть и не мешает VPN на этом же сервере.
docker run -d --name "$NAME" --restart unless-stopped --network host \
  --env-file .env -v "$APP_DIR/data:/app/data" "$NAME" >/dev/null
sleep 3
docker ps --filter "name=$NAME" --format "Контейнер {{.Names}}: {{.Status}}"
echo "Логи: docker logs -f $NAME"
