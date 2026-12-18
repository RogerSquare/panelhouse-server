# Development

## Layout

| | |
|---|---|
| `compose.yaml`, `setup.sh`, `.env.example` | What an install downloads |
| `compose.dev.yaml` | Builds the image from `src/` instead of pulling it |
| `src/hub.py` | Stands in front of Suwayomi on its port: people, devices, keys, the console's login and sessions, and what each kind of device may send |
| `src/console.py` | The console at `/panelhouse/` |
| `src/walkthrough.py` | The first-time setup's steps |
| `src/connect.py` | The feed's routes for adding devices: codes, claims, invites, addresses |
| `src/feed.py` | Home's rows (`feed.json`), built from the installed sources every few hours; starts everything |
| `src/dedupe.py` | Finds series added from two sources (`DEDUPE_DRY_RUN=false` removes the extra copy) |
| `src/backfill.py` | The optional back-catalog downloader |
| `src/reset_login.py` | Clears a forgotten console password |
| `tests/` | Checks for the console, the hub, the feed port, the setup and database upgrades |
| `tools/demo.py` | The console with made-up people, no Suwayomi needed |
| `tools/screenshots.py` | Takes the console screenshots in `docs/images` from the demo |

The code is plain Python 3.12 with two packages in the image (Pillow, segno). No framework.

## Tests

```sh
python tests/test_console.py
python tests/test_setup.py
python tests/test_feed.py
python tests/test_hub_db.py
python tests/test_rules.py
python tests/test_setup_sh.py
```

`tests/test_live.py` runs against a real Suwayomi instead: every query the app sends must still fit it, and the
hub's rules must hold with it behind. GitHub runs it on every push against the version `compose.yaml` pins, so
moving a pin on checks the app's queries first. To run it yourself, start a new, empty Suwayomi with `basic_auth`
(it refuses one with a library) and set `SUWAYOMI_URL`, `AUTH_USERNAME` and `AUTH_PASSWORD`.

The others need nothing installed: they run the real hub, console, setup and feed port against a pretend Suwayomi on
local ports, upgrade databases in the layouts of earlier releases, and run `setup.sh` (installs and updates)
with a fake `docker` and a local stand-in for GitHub (this one needs `sh`).
GitHub runs them on every push and pull request.

## Releasing

1. In `CHANGELOG.md`, rename **Unreleased** to the version and date (`## X.Y.Z (YYYY-MM-DD)`) and commit.
2. Push a tag `vX.Y.Z` on main. The Image workflow runs the tests, builds the images (`X.Y.Z`, `X.Y`, `latest`,
   each knowing its version for the console) and makes a GitHub release with that section of the changelog as
   its notes and `compose.yaml`, `env.example` and `setup.sh` attached, which installs and updates download.

Consoles on earlier releases show an Update button within a day.

`compose.yaml` pins Suwayomi and FlareSolverr. To move them on, change the versions there: the live test then runs
the app's queries against the new Suwayomi. Also check a fresh install and the first-time setup before the release.
When the app's queries change, update `tests/app_queries.py`.

## Changing hub.db

`hub.db` has a layout number (`PRAGMA user_version`). To add a table or a column, add a step to the end of
`MIGRATIONS` in `src/hub.py`: a function that takes the database from the previous layout to the next. Never change a
step that's in a release, since databases out there have already taken it. Each step runs whole or not at all, and a
copy of the database is kept before upgrading. Add a check to `tests/test_hub_db.py` that a database in the previous
layout keeps its people, devices and settings.

## The demo console

```sh
pip install segno
python tools/demo.py            # a server that's set up, with made-up people
python tools/demo.py --fresh    # a new server: the setup opens after signing in
```

Open `http://localhost:4567/panelhouse/` and sign in as `demo` / `demo-password`.

## Screenshots

```sh
pip install playwright segno
python tools/screenshots.py     # uses Google Chrome; --browser chromium after `playwright install chromium`
```

This retakes every console picture in `docs/images` from the demo, in light and dark where the docs use both. The
app's pictures (`app-*.png`) come from the Panelhouse app's UI tests.

## Run your changes

```sh
cp .env.example .env            # then set AUTH_USERNAME and AUTH_PASSWORD
mkdir -p data/suwayomi data/downloads data/feed data/hub
docker compose -f compose.yaml -f compose.dev.yaml up -d --build
```

## Releases

Every push to `main` publishes `ghcr.io/rogersquare/panelhouse-server:main`. A tag such as `v1.2.0` publishes
`1.2.0`, `1.2` and `latest`, for 64-bit Intel/AMD and ARM. Installs follow `latest` unless they set
`PANELHOUSE_VERSION`.
