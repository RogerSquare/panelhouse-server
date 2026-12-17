# First-time setup

Open the console at `http://<this computer>:4567/panelhouse/` and sign in with the login `setup.sh` printed (it's
also in `.env`). A new server goes straight into five short steps. The dots at the top show where you are, and
each one goes back to its step.

<p>
  <img src="images/login.png" width="260" alt="The console's sign-in: username and password">
</p>

## 1. Name

<img src="images/setup-name.png" width="260" alt="Step 1, Name: one field with the server's name">

What the app and the console call this server, for example "Home Library". People you invite see it too.

## 2. Password

<img src="images/setup-password.png" width="260" alt="Step 2, Password: username, new password, and the password again">

A login of your own for the console, at least 10 characters. It replaces the made-up one from `setup.sh` for the
console, Suwayomi's web page and Paperback, and signs every other browser out. Suwayomi itself keeps the login in
`.env`, so nothing breaks inside the stack. **Skip** keeps the made-up login.

Forgot it later? See [Troubleshooting](troubleshooting.md#forgot-the-console-password).

## 3. Away from Home

<img src="images/setup-away.png" width="260" alt="Step 3, Away from Home: Home Only or My Address">
<img src="images/setup-away-address.png" width="260" alt="My Address chosen: a server address and a feed address">

How phones reach the server when they aren't on your home network.

- **Home Only**: phones connect at home and nowhere else.
- **My Address**: you already reach this computer from outside, through Tailscale, a tunnel or a reverse proxy.
  Enter two addresses, one for the server (port 4567) and one for the feed (port 4580).

The console checks that both addresses reach this very server before it saves them, and shows what it found
under the fields. If an address only works from outside your network, **Save Anyway** keeps it.

Phones switch between the home and away addresses by themselves. Setting this up is explained in
[Away from home](away-from-home.md).

## 4. Extensions

<img src="images/setup-extensions.png" width="260" alt="Step 4, Extensions: a list of repositories and a field to add one">

Where Suwayomi installs sources from. Paste the address of an extension repository you trust (it usually ends in
`index.min.json` or `index.json`) and tap **Add**. Panelhouse doesn't come with one.

Adding a repository doesn't install anything yet. Install sources afterwards in the app (**Settings**, your
server, **Extensions**) or on Suwayomi's own web page (**Open** on the console).

## 5. Your Device

<img src="images/setup-device.png" width="260" alt="Step 5, Your Device: a QR code, its code, Open in Panelhouse and Finish">

Point your iPhone's Camera at the QR code, or scan it in Panelhouse (**Scan QR Code** on its first screen). The app
shows the server, checks the connection, and adds it with one tap. If you're reading this on the iPhone itself,
tap **Open in Panelhouse** instead. The step shows **Added** when it worked.

The code works once and for 10 minutes; a new one appears after that. Tap **Finish** to go to the console.

Don't have the app yet? See [The app](app.md).

## Later

**Set Up Later** at the bottom of each step skips the rest. The **Setup** button on the console (the sliders,
top right) comes back to these steps at any time.

Next: [the console](people.md), or [inviting people](people.md#invite-someone).
