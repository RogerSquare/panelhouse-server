"""Adding this server to the Panelhouse app, and the people who have it (see hub.py).

The pages for people (QR codes, the people and their devices, invites) are in the console, on the server address
under /panelhouse/ (console.py); /connect and /admin here send a browser there. The app talks to these:

Routes (on the feed's port)
  GET  /connect, /admin     a browser: on to the console                                 anyone
  GET  /connect/status      {"state": "waiting" | "claimed" | "expired"}                admin login or a device
  GET  /connect/addresses   {"away": {"server", "feed"}, "accounts": true}              admin login or a device
  POST /connect/invite      {"guest": bool, "name"?} -> {"code", "expires"}             admin login or a device
  POST /connect/claim       {"code", "device"} -> {"name", "token", "role", "guest", "person"}   rate limited
  POST /connect/enroll      {"guest", "device"} -> {"token", "role", "person"}         admin login
  POST /connect/leave       {} -> {"ok": true}: this device's token stops working          a device

Enroll is how devices added before accounts (holding the admin login) move to tokens of their own; after they
have, change the admin password and the old one stops working everywhere. Leave is a device removing the server
in the app, so it drops off the owner's list.

Away addresses (AWAY_SERVER_URL, AWAY_FEED_URL: Tailscale or a public address) go into every link, and the app
switches to them by itself when the home address can't be reached.

Invites made in the app (Share Source) last CONNECT_INVITE_HOURS, since a link sent in Messages may be opened later.
A device with full access can invite a guest or add another device of its own; a guest's device can't share.
"""
import json
import os
import threading
import time
import urllib.parse

from hub import CONSOLE, LOCKED, LOGIN_WINDOW, OWNER, address_of

CODE_MINUTES = float(os.environ.get("CONNECT_CODE_MINUTES", "10"))
INVITE_HOURS = float(os.environ.get("CONNECT_INVITE_HOURS", "168"))
# Wrong codes allowed per address in FAILURE_WINDOW seconds before claims are refused for a while
MAX_FAILURES = int(os.environ.get("CONNECT_MAX_FAILURES", "10"))
FAILURE_WINDOW = 600

SERVER_NAME = os.environ.get("SERVER_NAME", "Panelhouse")
# How phones reach Suwayomi (the hub) and this feed. Empty: the address this page was opened at.
PUBLIC_SERVER_URL = os.environ.get("PUBLIC_SERVER_URL", "").rstrip("/")
PUBLIC_FEED_URL = os.environ.get("PUBLIC_FEED_URL", "").rstrip("/")
SERVER_PORT = os.environ.get("PUBLIC_SERVER_PORT", "4567")
FEED_PORT = os.environ.get("PUBLIC_FEED_PORT", "4580")
# Away from home (Tailscale or a public address): the app switches to these when the home address doesn't answer
AWAY_SERVER_URL = os.environ.get("AWAY_SERVER_URL", "").rstrip("/")
AWAY_FEED_URL = os.environ.get("AWAY_FEED_URL", "").rstrip("/")
# Back Room: added to the app as a hidden source
CONNECT_HIDDEN = os.environ.get("CONNECT_HIDDEN", "false").lower() == "true"


class Settings:
    """The server's settings as they stand: the ones set on the console's setup (in the hub's database) over the
    environment's. An empty value set there means none (the environment's is not used)."""

    hub = None  # set at start

    def _get(self, key, env):
        value = self.hub.setting(key) if self.hub else None
        return env if value is None else value

    @property
    def name(self):
        return self._get("server_name", SERVER_NAME)

    @property
    def public_server(self):
        return self._get("public_server", PUBLIC_SERVER_URL)

    @property
    def public_feed(self):
        return self._get("public_feed", PUBLIC_FEED_URL)

    @property
    def away_server(self):
        return self._get("away_server", AWAY_SERVER_URL)

    @property
    def away_feed(self):
        return self._get("away_feed", AWAY_FEED_URL)

    @property
    def away_kind(self):
        """How phones get in away from home: "" (they don't), "address", "tailscale", "cloudflare"."""
        return self._get("away_kind", "address" if AWAY_SERVER_URL else "")


settings = Settings()


class Pairing:
    """Claims with a limit on wrong guesses; the codes themselves live in the hub."""

    def __init__(self, hub, clock=time.time):
        self.hub = hub
        self.clock = clock
        self.failures = {}  # address -> [t, ...]
        self.lock = threading.Lock()

    def claim(self, code, address, device):
        """(status, body) for a claim from this address."""
        now = self.clock()
        with self.lock:
            recent = [t for t in self.failures.get(address, []) if t > now - FAILURE_WINDOW]
            # Also a cap for everyone together: forwarded addresses can be made up
            everyone = [t for t in self.failures.get("*", []) if t > now - FAILURE_WINDOW]
            self.failures[address], self.failures["*"] = recent, everyone
            if len(recent) >= MAX_FAILURES or len(everyone) >= MAX_FAILURES * 10:
                return 429, {"error": "Too many wrong codes. Try again in a few minutes."}
        result = self.hub.claim(code, device)
        if result is None:
            with self.lock:
                recent.append(now)
                everyone.append(now)
            return 404, {"error": "This code has expired or was already used. Ask for a new one."}
        role, person, token = result
        return 200, {"name": settings.name, "token": token, "role": role, "guest": role == "guest", "person": person}


def addresses(headers):
    """(server URL, feed URL) as phones will reach them."""
    host = headers.get("X-Forwarded-Host") or headers.get("Host") or "localhost"
    scheme = "https" if headers.get("X-Forwarded-Proto", "").lower() == "https" else "http"
    feed = settings.public_feed or f"{scheme}://{host}"
    if settings.public_server:
        return settings.public_server, feed
    hostname = host
    if host.startswith("["):  # [::1]:4580
        hostname = host[: host.index("]") + 1]
    elif host.count(":") == 1:
        hostname = host.split(":")[0]
    return f"http://{hostname}:{SERVER_PORT}", feed


def _host(headers):
    return (headers.get("X-Forwarded-Host") or headers.get("Host") or "localhost").lower()


def _hostname(host):
    if host.startswith("["):  # [::1]:4567
        return host[: host.index("]") + 1]
    return host.split(":")[0] if host.count(":") == 1 else host


def _netloc(url):
    return urllib.parse.urlsplit(url).netloc.lower() if url else ""


def addresses_here(headers):
    """(server URL, feed URL) as phones will reach them, for a page opened at the server address (the console)."""
    host = _host(headers)
    away, away_feed = settings.away_server, settings.away_feed
    if away and host == _netloc(away):
        return settings.public_server or away, settings.public_feed or away_feed or away
    scheme = "https" if headers.get("X-Forwarded-Proto", "").lower() == "https" else "http"
    return (settings.public_server or f"{scheme}://{host}",
            settings.public_feed or f"http://{_hostname(host)}:{FEED_PORT}")


def console_address(headers):
    """The server address as this browser reaches it: the away one when it opened the away feed."""
    if settings.away_server and _host(headers) == _netloc(settings.away_feed):
        return settings.away_server
    return addresses(headers)[0]


def app_link(server, feed, code, guest):
    values = [("v", "1"), ("name", settings.name), ("server", server), ("feed", feed), ("claim", code)]
    if guest:
        values.append(("guest", "1"))
    if CONNECT_HIDDEN:
        values.append(("hidden", "1"))
    if settings.away_server:
        values.append(("away", settings.away_server))
        if settings.away_feed:
            values.append(("awayFeed", settings.away_feed))
    return "panelhouse://add-source?" + "&".join(f"{k}={urllib.parse.quote(v, safe='')}" for k, v in values)



class ConnectRoutes:
    """Mixed into the feed's request handler; `pairing` is the shared Pairing (with `pairing.hub`)."""
    pairing = None

    def handle_connect_get(self):
        path, _, query = self.path.partition("?")
        if path not in ("/connect", "/connect/", "/connect/status", "/connect/addresses", "/connect/ping",
                        "/admin", "/admin/"):
            return False
        if path == "/connect/ping":  # the setup's check that an address reaches this server
            self._json(200, {"panelhouse": self.pairing.hub.setting("instance")})
            return True
        if path in ("/connect", "/connect/", "/admin", "/admin/"):
            # The pages are in the console now, at the server address
            where = "/" if path.startswith("/admin") else ("/connect?guest=1" if "guest=1" in query else "/connect")
            return self._redirect(console_address(self.headers) + CONSOLE + where)
        hub = self.pairing.hub
        role, device = hub.who(self.headers.get("Authorization"), address_of(self))
        params = urllib.parse.parse_qs(query)
        if role in ("admin", "full", "guest"):
            if path == "/connect/addresses":
                away = {"server": settings.away_server, "feed": settings.away_feed if settings.away_server else ""}
                self._json(200, {"away": away, "accounts": True})
            else:
                self._json(200, {"state": hub.invite_state((params.get("code") or [""])[0])})
            return True
        self._ask_for_login(role)
        return True

    def handle_connect_post(self):
        path = self.path.partition("?")[0]
        if path not in ("/connect/claim", "/connect/invite", "/connect/enroll", "/connect/leave"):
            return False
        length = min(int(self.headers.get("Content-Length") or 0), 8192)
        raw = self.rfile.read(length) if length else b""
        hub = self.pairing.hub
        try:
            body = json.loads(raw or b"{}")
            if not isinstance(body, dict):
                body = {}
        except ValueError:
            body = {}
        if path == "/connect/claim":
            address = address_of(self)
            status, answer = self.pairing.claim(str(body.get("code", "")), address, str(body.get("device") or "Device"))
            self._json(status, answer)
            return True
        role, device = hub.who(self.headers.get("Authorization"), address_of(self))
        if role in ("revoked", "locked"):
            self._ask_for_login(role)
            return True
        if path == "/connect/leave":
            if role not in ("full", "guest"):
                self._json(400, {"error": "Only a device can leave."})
                return True
            hub.revoke(device)
            self._json(200, {"ok": True})
            return True
        guest = body.get("guest") is True
        if path == "/connect/enroll":
            if role != "admin":
                self._json(401, {"error": "Sign in with this server's login."})
                return True
            role_name, person, token = hub.enroll(str(body.get("device") or "Device"), guest)
            self._json(200, {"token": token, "role": role_name, "person": person})
            return True
        # /connect/invite (a guest's name, when given, is how they show on the console)
        minutes = INVITE_HOURS * 60
        name = str(body.get("name") or "").strip()[:60] or None
        if role == "admin":
            code = hub.new_invite("guest", name=name, minutes=minutes) if guest \
                else hub.new_invite("full", person=OWNER, minutes=minutes)
        elif role == "guest":
            self._json(403, {"error": "Guests can't share this server."})
            return True
        elif role == "full":
            code = hub.invite_for(device, guest, minutes, name)
        else:
            code = None
        if not code:
            self._json(401, {"error": "Sign in with this server's login."})
            return True
        self._json(200, {"code": code, "expires": int(time.time() + minutes * 60)})
        return True

    def _ask_for_login(self, role):
        if role == "revoked":
            self._json(403, {"error": "Your access to this server was removed."}, {"X-Panelhouse-Access": "revoked"})
        elif role == "locked":
            self._json(429, {"error": LOCKED}, {"Retry-After": str(LOGIN_WINDOW)})
        else:
            self._send(401, "text/plain; charset=utf-8", b"Sign in with this server's login.",
                       {"WWW-Authenticate": f'Basic realm="{settings.name}", charset="UTF-8"'})

    def _redirect(self, where):
        self.send_response(303)
        self.send_header("Location", where)
        self.send_header("Content-Length", "0")
        self.end_headers()
        return True

    def _json(self, status, body, extra=None):
        self._send(status, "application/json", json.dumps(body).encode(), extra)

    def _send(self, status, content_type, body, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)
