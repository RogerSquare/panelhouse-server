#!/bin/sh
# Panelhouse server, first run: gets compose.yaml if it isn't here, makes a login (.env) and the data folders, and
# starts everything. The rest (the server's name, your own password, reaching it away from home, extensions, your
# first device) is a walkthrough on the console, the first time you sign in there.
# Run it again any time: an existing .env is kept.
#   PANELHOUSE_USER, PANELHOUSE_NAME set the first login's username and the server's name (else: reader, Panelhouse).
#
#   sh setup.sh update    the newest release: its compose.yaml (the old one is kept as compose.yaml.bak), then
#                         new images, then a restart. Changes of your own belong in compose.override.yaml.
set -eu
cd "$(dirname "$0")"
# Where files come from, tried in order: the latest release, then the main branch (before the first release).
# PANELHOUSE_REPO: other places instead (space-separated), e.g. a fork's raw files.
SOURCES=${PANELHOUSE_REPO:-"https://github.com/RogerSquare/panelhouse-server/releases/latest/download https://raw.githubusercontent.com/RogerSquare/panelhouse-server/main"}

if ! docker compose version >/dev/null 2>&1; then
  echo "Panelhouse needs Docker with the compose plugin (the 'docker compose' command)." >&2
  exit 1
fi

download() { # url file: all or nothing (a file in use, like this script, is replaced, not rewritten)
  if command -v curl >/dev/null 2>&1; then curl -fsSL "$1" -o "$2.part" 2>/dev/null
  else wget -qO "$2.part" "$1" 2>/dev/null; fi || { rm -f "$2.part"; return 1; }
  mv -f "$2.part" "$2"
}

get() { # file: download it from the first source that has it
  # A release's files can't start with a dot: .env.example is env.example there
  case $1 in .*) released=${1#.} ;; *) released=$1 ;; esac
  for source in $SOURCES; do
    case $source in */releases/*) name=$released ;; *) name=$1 ;; esac
    download "$source/$name" "$1" && return 0
  done
  echo "Couldn't download $1 (from: $SOURCES)." >&2
  return 1
}

if [ "${1:-}" = update ]; then
  if [ ! -f .env ]; then
    echo "Nothing to update here (no .env): run  sh setup.sh  to install." >&2
    exit 1
  fi
  [ -f compose.yaml ] && cp compose.yaml compose.yaml.bak
  echo "Downloading the newest compose.yaml"
  get compose.yaml
  get .env.example
  if [ -f compose.yaml.bak ] && cmp -s compose.yaml compose.yaml.bak; then rm -f compose.yaml.bak
  elif [ -f compose.yaml.bak ]; then echo "compose.yaml changed (the old one is compose.yaml.bak)."; fi
  docker compose pull
  docker compose up -d
  get setup.sh || true
  echo
  echo "Panelhouse server is updated."
  exit 0
fi

for file in compose.yaml .env.example; do
  if [ ! -f "$file" ]; then
    echo "Downloading $file"
    get "$file"
  fi
done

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
