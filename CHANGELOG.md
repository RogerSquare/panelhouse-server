# Changes

How to update: [Updating](docs/updating.md) (`sh setup.sh update`).

## 0.2.0 (2026-12-18)

**Security: update soon if anyone has guest access to your server.**

- A guest could change the server (settings, extensions, downloads) by hiding a request behind a comment. Guests'
  requests are now read the way Suwayomi reads them, and devices may only send requests shaped like the app's.
- The feed port listed its folder and served the library's titles and the duplicates report to anyone. It now
  serves Home's rows and their covers, and nothing else.
- Wrong passwords are limited everywhere the server's login is taken (the console, apps like Paperback, the feed's
  routes): ten from one address lock it out for up to ten minutes. App devices use keys and aren't affected.

Also:

- `sh setup.sh update`: the newest release's `compose.yaml`, new images, a restart. Releases now carry the install
  files.
- Suwayomi and FlareSolverr are pinned to the versions each release is tested with (v2.4.2373, v3.5.2).
  `SUWAYOMI_VERSION` and `FLARESOLVERR_VERSION` in `.env` choose others.
- People and devices are copied once a day to `data/hub/backups` (the last 7 days); their files are readable by
  their owner only.
- The database of people and devices upgrades itself step by step on a new release, keeping a copy from before.
- The console has a **Duplicates** page, shows which Panelhouse it is, and an Update button when a newer release is
  out (it asks GitHub once a day; `UPDATE_CHECK=false` turns that off).
- Docker reports the server healthy when both its ports answer.

## 0.1.0 (2026-12-17)

The first release: Suwayomi, FlareSolverr and Panelhouse (the hub in front of Suwayomi, the console with people and
devices, invites and the first-time setup, Home's rows).
