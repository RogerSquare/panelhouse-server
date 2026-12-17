# The app

Panelhouse is a manga and webtoon reader for iPhone and iPad (iOS and iPadOS 18 or later) that reads from your
server: a Home of curated rows, your library, updates, search across your sources, downloads for offline reading,
and a reader for pages and vertical strips.

## Get it

Panelhouse is in beta on TestFlight, Apple's app for testing apps before they reach the App Store.

1. On the iPhone or iPad, open **[testflight.apple.com/join/gzh67ebc](https://testflight.apple.com/join/gzh67ebc)**.
2. Install **TestFlight** if it asks, then tap **Accept** and **Install**.

TestFlight builds expire after 90 days; TestFlight offers the newer build before then.

## Add your server

<img src="images/app-welcome.png" width="260" alt="Panelhouse's first screen: Scan QR Code, Paste a copied link, or type a server's address">
<img src="images/app-add.png" width="260" alt="The server card: Panelhouse, panelhouse.local:4567, Connected, Add Server">

1. Show a QR code for your device: the setup's last step, or on the console, open your own row under People and
   tap **Add Device**.
2. Scan it with the iPhone's Camera, or tap **Scan QR Code** on Panelhouse's first screen.
3. Panelhouse shows the server and checks the connection. Tap **Add Server**.

Nothing to type: the code inside is one-time, and the app trades it for a key of its own. Your password never
leaves the server.

## An empty Home

<img src="images/app-no-sources.png" width="260" alt="Home on a new server: No Sources Yet, install sources in Settings">

A new server has nothing to read until you install sources. In Panelhouse: **Settings**, your server,
**Repositories** (if the setup didn't add one), then **Extensions**, and install the sources you want. Home fills in
within a few minutes; **Try Again** checks sooner.

## Share it

<img src="images/app-share.png" width="260" alt="Share Source: a QR code, Share, Copy Link, and Share as Guest">

**Settings**, your server, **Share Source** shows a QR code for another device. Scan it on that device, or send it
with **Share…** (AirDrop, Messages) or **Copy Link**. Each invite works once, for a week, and has no password in it.
A new one appears once it's used.

- **Your own devices**: share as it is. They get full access, like this one.
- **Someone else**: turn on **Share as Guest** and enter their name. They get a library and reading progress of
  their own, and can't change the server.

Only full access can share. Guests can't pass the server on; add their other devices from the console instead
([People](people.md)).

## Home and away

If the server has an away address ([Away from home](away-from-home.md)), the app uses the home address on your home
network and switches to the away address by itself when home doesn't answer, and back when you're home. Devices
added before the away address was set pick it up on their own. **Settings**, your server, **Away from Home** shows
both addresses and which one is in use.

## Remove it

**Settings**, your server, **Remove Source** removes the server and its downloads from this device, and takes the
device off the server's list. If you remove a person or a device on the console instead, the app removes the server
and its downloads the next time it connects.

## Paperback

[Paperback](https://paperback.moe) still works with the server through its Suwayomi extension: use the server
address (`http://<this computer>:4567`) and the console's login.
