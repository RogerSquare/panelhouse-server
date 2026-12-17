# Install

Panelhouse runs as three Docker containers on a computer that stays on. Everything lives in one folder: the
compose file, a `.env` file with your settings, and `data/` with the library and downloads.

Tested on Ubuntu Linux. The other systems below use the same files and commands, with the differences noted.

## Linux

1. Install [Docker Engine](https://docs.docker.com/engine/install/) with the compose plugin. Check it with
   `docker compose version`.
2. Make a folder for Panelhouse and run the setup in it:

   ```sh
   mkdir panelhouse && cd panelhouse
   curl -fsSLO https://raw.githubusercontent.com/RogerSquare/panelhouse-server/main/setup.sh
   sh setup.sh
   ```

   If Docker needs `sudo` on your machine, run `sudo sh setup.sh` instead.
3. Open the address it prints, `http://<this computer>:4567/panelhouse/`, and sign in with the login it printed.
   The [first-time setup](first-setup.md) starts.

The first start takes a minute or two: Docker downloads the images, and Suwayomi sets itself up.

**With git** instead of `curl`:

```sh
git clone https://github.com/RogerSquare/panelhouse-server.git
cd panelhouse-server
sh setup.sh
```

## Synology (DSM 7.2 or later)

1. In **Package Center**, install **Container Manager**.
2. Turn on SSH: **Control Panel**, **Terminal & SNMP**, **Enable SSH service**.
3. Connect with SSH, become root, and run the setup in a folder of its own:

   ```sh
   sudo -i
   mkdir -p /volume1/docker/panelhouse && cd /volume1/docker/panelhouse
   curl -fsSLO https://raw.githubusercontent.com/RogerSquare/panelhouse-server/main/setup.sh
   sh setup.sh
   ```

To keep downloads in a shared folder (so you can see them in File Station), set `DOWNLOADS_DIR` in `.env`, for
example `DOWNLOADS_DIR=/volume1/Manga`, then run `docker compose up -d`. The folder must be writable by user 1000:
`chown -R 1000:1000 /volume1/Manga`.

## Unraid

1. From **Community Applications**, install the **Docker Compose Manager** plugin (it adds `docker compose`).
2. Open the terminal and run the setup in your appdata share:

   ```sh
   mkdir -p /mnt/user/appdata/panelhouse && cd /mnt/user/appdata/panelhouse
   curl -fsSLO https://raw.githubusercontent.com/RogerSquare/panelhouse-server/main/setup.sh
   sh setup.sh
   ```

## Mac

Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) (or OrbStack), then run the Linux
commands in Terminal. In **System Settings**, **Energy**, stop the Mac from sleeping, or phones can't reach it.

## Windows

Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) with the WSL 2 backend and a Linux
distribution such as Ubuntu from the Microsoft Store. Run the Linux commands in that distribution's terminal.
Windows Firewall may ask whether to allow Docker on private networks: allow it, so phones can connect.
`setup.sh` prints the address of the Linux side (often `172.x.x.x`); open the console at the Windows computer's
own address instead (`ipconfig` shows it), so phones get the right one.

## Portainer and other compose tools

The stack is a plain [compose.yaml](../compose.yaml). To run it without `setup.sh`:

1. Copy the settings from [.env.example](../.env.example) and set at least `AUTH_USERNAME` and `AUTH_PASSWORD`
   (start the password with a digit).
2. The compose file keeps everything under `./data`. In a Portainer stack, replace those paths with absolute
   folders on the host, and make them owned by user 1000 first (`chown -R 1000:1000 <folder>`): Suwayomi and
   Panelhouse run as that user.

## What's running

```sh
docker compose ps
```

| Container | Port | |
|---|---|---|
| `panelhouse` | 4567 | The server address: the console at `/panelhouse/`, the app, and Suwayomi's own web page |
| `panelhouse` | 4580 | The feed: Home's rows in the app, and adding devices |
| `suwayomi` | none | The library, sources and downloads, reachable only through Panelhouse |
| `flaresolverr` | none | Gets past Cloudflare checks, for Suwayomi only |

Phones need both ports. If a firewall runs on the computer, allow 4567 and 4580 from your home network.

## Settings

Settings live in `.env` next to `compose.yaml`. After changing it, run `docker compose up -d`.

| Setting | Default | |
|---|---|---|
| `AUTH_USERNAME`, `AUTH_PASSWORD` | made up by `setup.sh` | Suwayomi's login, and the console's until you set your own in the setup |
| `SERVER_NAME` | Panelhouse | The name the app shows (the setup can change it) |
| `SERVER_PORT`, `FEED_PORT` | 4567, 4580 | Ports on this computer |
| `DOWNLOADS_DIR` | `./data/downloads` | Where chapters are saved, as CBZ files |
| `AWAY_SERVER_URL`, `AWAY_FEED_URL` | none | Addresses away from home (the setup sets these too, and its setting wins) |
| `PUBLIC_SERVER_URL`, `PUBLIC_FEED_URL` | the address you open the console at | How phones reach it at home, if that's different (a reverse proxy) |
| `DEDUPE_DRY_RUN` | `true` | `false` keeps the best copy of a series added from two sources and removes the other |
| `PANELHOUSE_VERSION` | `latest` | Pin a release, for example `0.1.0` |
| `TZ` | `UTC` | Time zone, for example `America/Chicago` |

`setup.sh` also reads two settings for the first run: `PANELHOUSE_USER` (the login's username, default `reader`)
and `PANELHOUSE_NAME` (the server's name). For example: `PANELHOUSE_NAME="Home Library" sh setup.sh`.

## Folders

| Folder | Holds |
|---|---|
| `data/suwayomi` | Suwayomi's library database, extensions, settings and its automatic backups |
| `data/downloads` | Downloaded chapters (unless `DOWNLOADS_DIR` points elsewhere) |
| `data/hub` | People, devices and the console's settings |
| `data/feed` | Home's rows and the covers they show |

## Optional: download whole series

The back-catalog downloader queues every chapter of every series in your library, not just the ones you open.
It uses a lot of disk.

```sh
docker compose --profile backfill up -d
```
