# Updating and backups

Run these in the folder with `compose.yaml` (add `sudo` if Docker needs it).

## Update

```sh
curl -fsSLO https://raw.githubusercontent.com/RogerSquare/panelhouse-server/main/setup.sh
sh setup.sh update
```

This gets the newest release's `compose.yaml`, downloads the new images and restarts. Your library, people and
devices stay; devices don't need to be added again. Each release names the Suwayomi and FlareSolverr versions it
was tested with, so they move forward with it.

When `compose.yaml` changes, the old one is kept as `compose.yaml.bak`. Put changes of your own in a
`compose.override.yaml` next to it instead: Docker reads both, and updates leave that file alone.

- **Installed with git:** `git pull`, then `docker compose pull` and `docker compose up -d`.
- **Portainer:** paste the newest release's `compose.yaml` into the stack, then update it with **Re-pull image**.

The console shows which release it is at the bottom of its page, and an Update button (with a red dot) when a newer
one is out. For that it asks GitHub once a day, sending nothing about your server; `UPDATE_CHECK=false` in `.env`
turns it off. What changed in each release: [CHANGELOG](../CHANGELOG.md).

To stay on one Panelhouse release, set `PANELHOUSE_VERSION` in `.env` (for example `0.1.0`);
`SUWAYOMI_VERSION` and `FLARESOLVERR_VERSION` do the same for those two. Releases are listed on the
[releases page](https://github.com/RogerSquare/panelhouse-server/releases).

## Go back to an earlier version

Set `PANELHOUSE_VERSION` in `.env` to the release you want, then `docker compose up -d`.

When a release changes how people and devices are stored, it upgrades `data/hub/hub.db` on its first start and
keeps the copy from before as `data/hub/hub.db.layout-N.bak`. An earlier release won't start on the upgraded
database (`docker compose logs panelhouse` says why). To go back anyway, put that copy back; people and devices
added since the upgrade are lost:

```sh
docker compose stop panelhouse
cp data/hub/hub.db.layout-N.bak data/hub/hub.db     # N as in the copy's name
rm -f data/hub/hub.db-wal data/hub/hub.db-shm
docker compose up -d
```

## Old images

Docker keeps the old images around. `docker image prune` removes the ones no container uses any more (on a
computer that runs other things too, check what it lists first).

## Back up

What to keep:

| | |
|---|---|
| `.env` | The login and your settings |
| `data/hub` | People, devices and the console's settings |
| `data/suwayomi` | The library, extensions, Suwayomi's settings, and its own backups |
| `data/downloads` | Downloaded chapters: large, and can be downloaded again |

Stop the stack while copying, so the databases are copied in one piece:

```sh
docker compose stop
tar -czf panelhouse-backup.tar.gz .env data/hub data/suwayomi
docker compose start
```

Both keep copies by themselves, on the same disk: Panelhouse copies `data/hub` once a day to `data/hub/backups`
(the last 7 days; `BACKUP_DAYS` in `.env` changes that), and Suwayomi backs up the library (the **Backups** tool on
the console opens them). They help after a mistake, not after a failed disk: copy the folder somewhere else too.

### Undo a change to people and devices

Put back the copy from a day before (people and devices added since then are lost):

```sh
docker compose stop panelhouse
cp data/hub/backups/hub-2026-12-17.db data/hub/hub.db     # the day you want
rm -f data/hub/hub.db-wal data/hub/hub.db-shm
docker compose start panelhouse
```

## Restore or move to another computer

1. On the new computer, put `compose.yaml`, `.env` and the `data` folder in a folder of their own (unpack the
   backup there, and copy `compose.yaml` from the old one or from this repository).
2. Make the data writable for the containers: `sudo chown -R 1000:1000 data`.
3. `docker compose up -d`.

Devices keep their keys, since they're in `data/hub`. If the new computer has a different address, change it on
each device: **Settings**, your server, **Server** and **Discovery Feed**.

## Stop or uninstall

```sh
docker compose down          # stop everything; the data stays in ./data
docker compose up -d         # start again
```

To remove Panelhouse for good, run `docker compose down`, then delete the folder (with `sudo` if the data is owned
by user 1000). On each device, remove the server in the app: **Settings**, your server, **Remove Source**.
