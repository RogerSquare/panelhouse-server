# Panelhouse Server

Your own manga server for the [Panelhouse](docs/app.md) app on iPhone and iPad. It runs
[Suwayomi](https://github.com/Suwayomi/Suwayomi-Server) for the library and downloads, and adds a web console for
everything around it: a guided first setup, adding devices with a QR code, and inviting people.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/console-dark.png">
    <img src="docs/images/console.png" width="820"
      alt="The console: Suwayomi's library, updates, extensions and downloads, its tools, and the people who read from the server">
  </picture>
</p>

- **One command to start.** Docker on any computer that stays on: a Linux box, a NAS or a Mac.
- **Guided setup.** The first sign-in walks you through the name, your password, reaching it away from home,
  extensions, and your first device.
- **Add devices with a QR code.** Nobody types a password into a phone: each device gets its own key, and you
  can take it back at any time.
- **Invite people.** Guests get their own library and reading progress and can't change the server. Made for a
  household or a group of a hundred.
- **Home and away.** Phones use your home address at home and switch to an away address by themselves.

## What you need

- A computer that stays on, with [Docker](https://docs.docker.com/engine/install/) and its compose plugin: Linux,
  a NAS (Synology, Unraid), a Mac, or Windows with WSL. 64-bit Intel/AMD or ARM. About 1 GB of free memory, plus
  room for downloads.
- An iPhone or iPad on iOS or iPadOS 18 or later, with the Panelhouse app
  ([TestFlight beta](https://testflight.apple.com/join/gzh67ebc)).

## Install

In a terminal on that computer:

```sh
mkdir panelhouse && cd panelhouse
curl -fsSLO https://raw.githubusercontent.com/RogerSquare/panelhouse-server/main/setup.sh
sh setup.sh
```

`setup.sh` downloads the compose file, makes up a login, and starts everything. It prints the login and the
console's address:

```
Panelhouse server is starting.
  First login (also in .env): reader / 4kq8x2mzp7wa
  Open  http://192.168.1.10:4567/panelhouse/  and sign in: a short setup walks you through the rest.
```

Open that address in a browser and sign in. The [first-time setup](docs/first-setup.md) takes it from there.

On a NAS, or without `curl`: see [Install](docs/install.md).

## Docs

| | |
|---|---|
| [Install](docs/install.md) | Linux, Synology, Unraid, Mac, Windows; ports and folders |
| [First-time setup](docs/first-setup.md) | The five steps after the first sign-in |
| [The app](docs/app.md) | Getting Panelhouse, adding the server, sharing it |
| [People and devices](docs/people.md) | Invites, guests, removing someone, large groups |
| [Away from home](docs/away-from-home.md) | Tailscale, Cloudflare Tunnel, or your own address |
| [Updating and backups](docs/updating.md) | Updates, backups, moving, uninstalling |
| [Changes](CHANGELOG.md) | What each release changed |
| [Troubleshooting](docs/troubleshooting.md) | When something doesn't work, and a forgotten password |
| [Development](docs/development.md) | The code, tests, the demo console and screenshots |

## How it fits together

```mermaid
flowchart LR
  app["Panelhouse app"] -- ":4567" --> hub
  app -- ":4580 Home's rows" --> hub
  browser["Browser"] -- ":4567/panelhouse/" --> hub
  hub["Panelhouse<br/>console, people, devices"] --> suwayomi["Suwayomi<br/>library, downloads"]
  suwayomi --> flaresolverr["FlareSolverr"]
```

Three containers. **Panelhouse** stands in front of Suwayomi on its port and checks who's asking: the console's
sign-in, or a device's own key. **Suwayomi** keeps the library, the sources and the downloads, and isn't reachable
from outside. **FlareSolverr** gets Suwayomi past Cloudflare checks on sources that use them.

## Sources

Panelhouse doesn't come with any sources. You add an extension repository you trust (the setup asks for one),
then install sources from it. What you read and download, and whether that's allowed where you live, is up to
you.

## License

[MIT](LICENSE). Panelhouse builds on [Suwayomi](https://github.com/Suwayomi/Suwayomi-Server) and
[FlareSolverr](https://github.com/FlareSolverr/FlareSolverr), which have licenses of their own.
