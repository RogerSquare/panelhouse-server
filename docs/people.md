# The console, people and devices

The console is at `http://<this computer>:4567/panelhouse/`. A browser stays signed in for 30 days. Too many wrong
passwords from one address lock it out for a while.

<img src="images/console-phone.png" width="260" alt="The console on a phone: Suwayomi's numbers and tools, then People">

## Suwayomi

The top of the console shows whether Suwayomi is running, and its numbers: series in the library, the last check
for new chapters, installed extensions (a red badge counts updates) and downloaded chapters (a blue badge counts
the queue). **Open** opens Suwayomi's own web page, already signed in. The tools below it go straight to its
**Sources**, **Repositories**, **Backups** and **Settings**.

## People

Everyone who reads from the server, with how many devices they have and when one was last seen. **You** are always
first. With a long list:

- **Search** finds people by their name or a device's name.
- **Filters**: **Full Access**, **Guests**, or **Inactive** (no device seen in 30 days).
- **Sort** by name, last seen, or newest first.

The list shows 100 people at a time, with a button for the rest.

## A person

<img src="images/person.png" width="260" alt="A person opened: their devices with last seen, and Add Device, Rename, Remove">

Tap a person to see their devices.

<img src="images/add-device.png" width="260" alt="Add Device: a QR code, its code, Open in Panelhouse, One use, 10 min">

- **Revoke** (the minus beside a device) takes the server away from that device only, for a lost phone, say.
- **Add Device** shows a QR code that adds another device to the same person, with the same access.
- **Rename** changes their name.
- **Remove** takes them off the server.

A device that loses the server removes it, and its downloads, the next time it connects.

## Invite someone

<img src="images/invite.png" width="260" alt="Invite: their name, Guest or Full Access, Make Invite">
<img src="images/invite-qr.png" width="260" alt="An invite for Riley Moore, Guest: a QR code, its code, Open in Panelhouse, One use, 7 days">

**Invite** asks for their name and what they can do, then shows a QR code for them to scan with their iPhone's
Camera. It works once, for 7 days.

For someone who isn't with you, share from the app instead: **Share Source** with **Share as Guest** sends the
invite over Messages or AirDrop ([The app](app.md#share-it)).

| | Guest | Full Access |
|---|---|---|
| Read everything on the server | Yes | Yes |
| Library and reading progress | Their own, on their device | The server's, shared with you |
| Install extensions, change settings | No | Yes |
| Share the server with others | No | Yes |

Pick **Full Access** only for people you'd trust with the server's settings. Someone with Full Access shares your
library and reading progress, so it suits your own devices or a partner's.

## Many at once

<img src="images/select.png" width="260" alt="Select mode: checkboxes on people, 3 Selected, Remove">

**Select** puts a checkbox on every person. Pick them one by one, or filter and tap **All Shown** (all inactive
guests, say), then **Remove**.

## Who can do what

Each device has a key of its own, which the app got from a QR code or invite. Nobody but you holds the server's
login. Panelhouse checks every request:

- **Guests** can read, search and refresh. Anything that changes the server is refused.
- **Full access** devices can also install extensions and change Suwayomi's settings, but never its login, its
  database or its backups.
- **The console's login** can do everything. Paperback and Suwayomi's web page use it.
