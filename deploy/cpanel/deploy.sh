#!/usr/bin/env bash
# Deploy UltraK to a cPanel account that runs Python apps with Phusion Passenger
# (for example InMotion shared hosting). Run it from a checkout on your own computer;
# it uses your SSH key and changes nothing outside the UltraK app, its database and
# one cron line.
#
#   deploy/cpanel/deploy.sh
#
# The first run creates the Python app, the PostgreSQL database and user, and a .env
# with generated secrets, and saves the board password to $PASSWORD_FILE on this
# computer. Later runs only upload, install, migrate and restart.

set -euo pipefail

SSH_TARGET=${SSH_TARGET:-robins67@199.250.218.32}
SSH_PORT=${SSH_PORT:-2222}
DOMAIN=${DOMAIN:-enochmgmt.com}
APP_URI=${APP_URI:-ultrak}                    # served at https://www.$DOMAIN/$APP_URI/
APP_ROOT=${APP_ROOT:-resumesite/ultrak}       # relative to the account's home
PYTHON_VERSION=${PYTHON_VERSION:-3.12}
PUBLIC_URL=${PUBLIC_URL:-https://www.$DOMAIN/$APP_URI}
PASSWORD_FILE=${PASSWORD_FILE:-$HOME/ultrak-board-password.txt}

REPO=$(cd "$(dirname "$0")/../.." && pwd)
SSH=(ssh -p "$SSH_PORT" -o BatchMode=yes "$SSH_TARGET")
RSYNC_SSH="ssh -p $SSH_PORT -o BatchMode=yes"

echo "==> Building the web app"
(cd "$REPO/frontend" && npm ci --silent && npm run build --silent)

echo "==> Creating the Python app if it does not exist"
"${SSH[@]}" bash -s -- "$APP_ROOT" "$DOMAIN" "$APP_URI" "$PYTHON_VERSION" <<'REMOTE'
set -euo pipefail
APP_ROOT=$1 DOMAIN=$2 APP_URI=$3 PYTHON_VERSION=$4
if [ ! -d "$HOME/virtualenv/$APP_ROOT/$PYTHON_VERSION" ]; then
  cloudlinux-selector create --json --interpreter=python --version="$PYTHON_VERSION" \
    --app-root="$APP_ROOT" --domain="$DOMAIN" --app-uri="$APP_URI" \
    --startup-file=passenger_wsgi.py --entry-point=application
fi
REMOTE

echo "==> Uploading"
rsync -az --delete -e "$RSYNC_SSH" \
  --exclude .venv --exclude .env --exclude tests --exclude __pycache__ \
  --exclude .pytest_cache --exclude .ruff_cache --exclude tmp --exclude static \
  --exclude stderr.log --exclude public \
  "$REPO/backend/" "$SSH_TARGET:$APP_ROOT/"
rsync -az --delete -e "$RSYNC_SSH" "$REPO/frontend/dist/" "$SSH_TARGET:$APP_ROOT/static/"

echo "==> Database, settings, packages, migrations, restart"
OUTPUT=$("${SSH[@]}" bash -s -- "$APP_ROOT" "$PYTHON_VERSION" "$PUBLIC_URL" "$APP_URI" <<'REMOTE'
set -euo pipefail
APP_ROOT=$1 PYTHON_VERSION=$2 PUBLIC_URL=$3 APP_URI=$4
cd "$HOME/$APP_ROOT"
PREFIX=$(whoami | cut -c1-8)
DB="${PREFIX}_ultrak"
# cPanel refuses a database user with the same name as its database.
DB_USER="${DB}u"

if [ ! -f .env ]; then
  umask 077
  db_password=$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')
  if ! uapi --output=json Postgresql list_databases | grep -q "\"database\":\"$DB\""; then
    uapi --output=json Postgresql create_database name="$DB" | grep -q '"status":1' \
      || { echo "Could not create database $DB" >&2; exit 1; }
  fi
  uapi --output=json Postgresql create_user name="$DB_USER" password="$db_password" \
    | grep -q '"status":1' || { echo "Could not create user $DB_USER" >&2; exit 1; }
  uapi --output=json Postgresql grant_all_privileges user="$DB_USER" database="$DB" \
    | grep -q '"status":1' || { echo "Could not grant $DB_USER" >&2; exit 1; }
  board_password=$(python3 -c 'import secrets; print(secrets.token_urlsafe(12))')
  cat > .env <<ENV
DATABASE_URL=postgresql://$DB_USER:$db_password@localhost:5432/$DB
AUTH=on
BOARD_PASSWORD=$board_password
SECRET_KEY=$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')
BASE_PATH=/$APP_URI
STATIC_DIR=$HOME/$APP_ROOT/static
PUBLIC_URL=$PUBLIC_URL
CORS_ORIGINS=[]
# Passenger stops idle workers, so cron runs the overdue check instead.
OVERDUE_CHECK_MINUTES=0
ENV
  chmod 600 .env
  echo "NEW_BOARD_PASSWORD=$board_password"
fi

VENV="$HOME/virtualenv/$APP_ROOT/$PYTHON_VERSION"
"$VENV/bin/pip" install --quiet --upgrade pip
"$VENV/bin/pip" install --quiet -r requirements.txt
"$VENV/bin/alembic" upgrade head >&2

# The site root is a Node app, and sub-folders inherit that, so say this one is WSGI.
HTACCESS="$HOME/public_html/$APP_URI/.htaccess"
if ! grep -q '^PassengerAppType wsgi' "$HTACCESS"; then
  {
    echo "PassengerAppType wsgi"
    echo "PassengerStartupFile passenger_wsgi.py"
    echo "PassengerAppLogFile $HOME/$APP_ROOT/tmp/passenger.log"
  } >> "$HTACCESS"
fi

mkdir -p tmp "$HOME/logs"
touch tmp/restart.txt

CRON="*/15 * * * * cd \$HOME/$APP_ROOT && $VENV/bin/python -m app.overdue >> \$HOME/logs/ultrak-overdue.log 2>&1"
if ! crontab -l 2>/dev/null | grep -qF "app.overdue"; then
  (crontab -l 2>/dev/null; echo "$CRON") | crontab -
fi
REMOTE
)

if grep -q '^NEW_BOARD_PASSWORD=' <<<"$OUTPUT"; then
  umask 077
  grep '^NEW_BOARD_PASSWORD=' <<<"$OUTPUT" | cut -d= -f2- > "$PASSWORD_FILE"
  echo "==> The board password is saved in $PASSWORD_FILE"
fi

echo "==> Checking $PUBLIC_URL"
sleep 3
# The host's firewall answers curl's default user agent with 406.
UA="Mozilla/5.0 (UltraK deploy check)"
curl -fsS -A "$UA" "$PUBLIC_URL/api/health"
echo
curl -fsS -A "$UA" "$PUBLIC_URL/" | grep -q '<title>UltraK</title>' && echo "Web app OK"
