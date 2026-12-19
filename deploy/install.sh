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
  if [ -z "${INSTALL_UPDATED:-}" ]; then
    git -C "$APP_DIR" pull --ff-only
    # pull мог поменять этот самый скрипт: перезапускаемся, чтобы выполнить уже новую версию
    INSTALL_UPDATED=1 exec bash "$APP_DIR/deploy/install.sh" "$@"
  fi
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

# Запись с сайта: API бота слушает 127.0.0.1:$API_PORT, наружу по HTTPS его отдаёт Caddy
grep -q '^API_PORT=' .env || echo 'API_PORT=8080' >> .env
API_PORT="$(grep '^API_PORT=' .env | tail -1 | cut -d= -f2)"
PUBLIC_IP="$(ip -4 route get 1.1.1.1 | awk '{for (i = 1; i <= NF; i++) if ($i == "src") print $(i + 1)}')"
API_DOMAIN="${API_DOMAIN:-${PUBLIC_IP//./-}.sslip.io}"

docker build -q -t "$NAME" .
docker rm -f "$NAME" >/dev/null 2>&1 || true
# --network host: боту нужен только исходящий доступ к api.telegram.org,
# так Docker не трогает сеть и не мешает VPN на этом же сервере.
docker run -d --name "$NAME" --restart unless-stopped --network host \
  --env-file .env -v "$APP_DIR/data:/app/data" "$NAME" >/dev/null
if [ "$API_PORT" != "0" ]; then
  # Тоже host network: Caddy занимает только порты 80 и 8443, порт 443 и сеть VPN не трогает
  mkdir -p caddy-data
  CADDY_ENV=(-e API_DOMAIN="$API_DOMAIN" -e API_PORT="$API_PORT" -e PORTFOLIO_API_PORT="${PORTFOLIO_API_PORT:-8081}")
  # Сначала проверяем конфиг: с ошибкой в Caddyfile старый Caddy остаётся работать, запись с сайта не ломается
  if docker run --rm "${CADDY_ENV[@]}" -v "$APP_DIR/deploy/Caddyfile:/etc/caddy/Caddyfile:ro" \
      caddy:2-alpine caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1; then
    docker rm -f barber-caddy >/dev/null 2>&1 || true
    docker run -d --name barber-caddy --restart unless-stopped --network host "${CADDY_ENV[@]}" \
      -v "$APP_DIR/deploy/Caddyfile:/etc/caddy/Caddyfile:ro" -v "$APP_DIR/caddy-data:/data" \
      caddy:2-alpine >/dev/null
  else
    echo "Caddyfile с ошибкой, Caddy не перезапущен. Подробности:"
    docker run --rm "${CADDY_ENV[@]}" -v "$APP_DIR/deploy/Caddyfile:/etc/caddy/Caddyfile:ro" \
      caddy:2-alpine caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile || true
  fi
fi

sleep 3
docker ps --filter "name=$NAME" --filter "name=barber-caddy" --format "Контейнер {{.Names}}: {{.Status}}"
if [ "$API_PORT" != "0" ]; then
  echo "Проверяю API записи с сайта (первый выпуск сертификата занимает до минуты)..."
  for _ in $(seq 1 20); do
    if curl -fsS "https://$API_DOMAIN:8443/api/health" >/dev/null 2>&1; then
      echo "API работает: https://$API_DOMAIN:8443/api/health"
      break
    fi
    sleep 3
  done || true
  curl -fsS "https://$API_DOMAIN:8443/api/health" >/dev/null 2>&1 \
    || echo "API пока не отвечает по HTTPS. Логи: docker logs barber-caddy"
fi
echo "Логи: docker logs -f $NAME"
