#!/bin/sh
# Panelhouse server, first run: gets compose.yaml if it isn't here, makes a login (.env) and the data folders, and
# starts everything. The rest (the server's name, your own password, reaching it away from home, extensions, your
# first device) is a walkthrough on the console, the first time you sign in there.
# Run it again any time: an existing .env is kept.
#   PANELHOUSE_USER, PANELHOUSE_NAME set the first login's username and the server's name (else: reader, Panelhouse).
set -eu
cd "$(dirname "$0")"
REPO=${PANELHOUSE_REPO:-https://raw.githubusercontent.com/RogerSquare/panelhouse-server/main}

if ! docker compose version >/dev/null 2>&1; then
  echo "Panelhouse needs Docker with the compose plugin (the 'docker compose' command)." >&2
  exit 1
fi

fetch() { # file: download it from the repo unless it's already here
  [ -f "$1" ] && return 0
  echo "Downloading $1"
  if command -v curl >/dev/null 2>&1; then curl -fsSL "$REPO/$1" -o "$1"
  else wget -qO "$1" "$REPO/$1"; fi
}
fetch compose.yaml
fetch .env.example

new_login=""
if [ -f .env ]; then
  echo "Keeping the login in .env."
else
  user=${PANELHOUSE_USER:-reader}
  name=${PANELHOUSE_NAME:-Panelhouse}
  # Digit first (iOS capitalises the first letter of a typed password), no look-alike characters.
  first=$(( $(od -An -N1 -tu1 /dev/urandom | tr -d ' ') % 8 + 2 ))
  rest=$(LC_ALL=C tr -dc 'abcdefghjkmnpqrstuvwxyz23456789' </dev/urandom | head -c 11)
  sed -e "s|^AUTH_USERNAME=.*|AUTH_USERNAME=$user|" \
      -e "s|^AUTH_PASSWORD=.*|AUTH_PASSWORD=$first$rest|" \
      -e "s|^SERVER_NAME=.*|SERVER_NAME=$name|" \
      .env.example > .env
  chmod 600 .env
  new_login="$user / $first$rest"
fi

# Made here, owned by you: Docker would make a missing one as root, and Suwayomi and Panelhouse (user 1000)
# couldn't write it.
mkdir -p data/suwayomi data/downloads data/feed data/hub
if [ "$(id -u)" = 0 ]; then
  chown -R 1000:1000 data
elif [ "$(id -u)" != 1000 ]; then
  echo "Note: Suwayomi and Panelhouse run as user 1000. If they can't write ./data, run: sudo chown -R 1000:1000 data"
fi

docker compose up -d

server_port=$(sed -n "s/^SERVER_PORT=//p" .env)
host=$(hostname -I 2>/dev/null | awk '{print $1}') || true
[ -n "$host" ] || host=$(hostname)
echo
echo "Panelhouse server is starting."
if [ -n "$new_login" ]; then echo "  First login (also in .env): $new_login"; fi
echo "  Open  http://$host:${server_port:-4567}/panelhouse/  and sign in: a short setup walks you through the rest."
