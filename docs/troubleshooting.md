# Troubleshooting

Commands run in the folder with `compose.yaml` (add `sudo` if Docker needs it). The logs usually say what's wrong:

```sh
docker compose ps                          # is everything running? (panelhouse: healthy)
docker compose logs --tail 50 panelhouse   # the console, the hub and the feed
docker compose logs --tail 50 suwayomi
```

## The console doesn't open

- Give it a minute or two after the first start: Docker downloads the images, and Suwayomi sets itself up.
- Check that all three containers are running (`docker compose ps`).
- Open it from a computer on the same network, at `http://<this computer>:4567/panelhouse/`. `localhost` works
  only on the server itself.
- If another program already uses port 4567 or 4580, `docker compose up` says "port is already allocated". Set
  `SERVER_PORT` or `FEED_PORT` in `.env` to free ports and run `docker compose up -d`.
- A firewall on the computer must allow ports 4567 and 4580 from your home network.

## Forgot the console password

If you set a password in the setup and lost it, this clears it, so the login in `.env` signs in again:

```sh
docker compose exec panelhouse python reset_login.py
docker compose restart panelhouse
```

The login is `AUTH_USERNAME` and `AUTH_PASSWORD` in `.env`. Devices keep working. Set a new password in
**Setup**, **Password**.

## "Too many tries" on the sign-in

Ten wrong passwords from one address lock that address out for up to ten minutes. Wait, then sign in again.

The count covers every place that takes the server's login: the console's sign-in, and apps or scripts that send it
directly (Paperback, for example, which then shows "Too many wrong logins"). If an old app keeps sending a password
you've since changed, it locks its own address: update the password there. The Panelhouse app isn't affected: its
devices use keys, not the password.

## The console says Not answering

A red dot and **Not answering** under the server's name mean Suwayomi is starting, or stopped. Check `docker compose logs suwayomi`. If it stopped because it couldn't write
its folder, the data isn't owned by user 1000: `sudo chown -R 1000:1000 data`, then `docker compose up -d`.

## The app can't connect

- At home, the phone must be on the same network as the server. The address it uses is in **Settings**, your
  server.
- Away from home, the server needs an [away address](away-from-home.md).
- Was the person or device removed on the console? Then the app removes the server by itself: invite them again.

## Home says No Sources Yet

The server has no sources installed. Install some in the app (**Settings**, your server, **Extensions**) or on
Suwayomi's web page (**Open** on the console). Home's rows fill in within a few minutes.

## A source doesn't load

Some sites block servers, change their pages, or sit behind Cloudflare checks. FlareSolverr handles many of the
checks, and the first visit can take a minute. If a source keeps failing, update its extension (the console's red
badge on Extensions counts updates), or use another source for that series.

## The QR code doesn't work

Each code works once, for 10 minutes (invites: 7 days). The page makes a new code when one is used or runs out;
reload it if it's been open a long time.

## Still stuck

[Open an issue](https://github.com/RogerSquare/panelhouse-server/issues) with what you did, what you expected, and
the last lines of `docker compose logs panelhouse`. Remove passwords and addresses you don't want public first.
