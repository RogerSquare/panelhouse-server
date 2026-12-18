"""Panelhouse Hub: people and devices in front of Suwayomi.

Suwayomi has one login. The hub keeps a list of people, each with their own devices, and every device signs in
with its own token. The hub stands in front of Suwayomi on its port (HUB_PORT): a request with a live device token,
or with the admin login (Paperback, Suwayomi's own web page), goes on to Suwayomi with the admin login; anything
else is refused. Revoking a device or removing a person takes effect on its next request: the hub answers 403 with
`X-Panelhouse-Access: revoked`, and the app removes the server and its downloads. Guests may read and refresh;
nothing that changes the server (extensions, settings, read marks on the server) gets through for them.

The admin login never leaves the server: devices only ever hold their token.

A browser signs in once on the console's form (console.py, under /panelhouse/ on this port) and gets a session
cookie that stands for the admin login here, so Suwayomi's own web page opens without the browser's login pop-up.
Changing the admin password ends every session.

The admin login can be changed on the console (stored here as a salted hash); Suwayomi itself keeps the login
from the environment, which only the hub uses, inside Docker.
"""
import base64
import hashlib
import hmac
import http.client
import json
import os
import re
import secrets
import select
import socket
import sqlite3
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HUB_PORT = int(os.environ.get("HUB_PORT", "4567"))
# Suwayomi as the hub reaches it (inside the compose network; not published)
HUB_UPSTREAM = os.environ.get("HUB_UPSTREAM", "http://suwayomi:4567").rstrip("/")
# Outside the feed's served folder: the feed serves /data as static files
HUB_DB = os.environ.get("HUB_DB", "/hub/hub.db")
# A copy of hub.db a day (people, devices, the console's settings), kept this many days, in backups/ beside it
BACKUP_DAYS = int(os.environ.get("BACKUP_DAYS", "7"))

OWNER = 1  # the server owner's account: their own devices join it
GUEST_MUTATIONS = {"fetchChapters", "fetchManga", "fetchChapterPages", "fetchSourceManga"}
HOP_HEADERS = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer",
               "trailers", "transfer-encoding", "upgrade", "host", "content-length", "authorization"}
SEEN_EVERY = 60  # seconds between last-seen writes per device
REVOKED = "Your access to this server was removed."
SESSION_COOKIE = "panelhouse_session"
SESSION_DAYS = 30
LOGIN_ROUNDS = 200_000  # PBKDF2-SHA256 for a changed admin password
LOGIN_CACHE = 600  # seconds a checked Basic header is trusted without hashing again (Paperback sends one per request)
# Wrong admin logins (the console's form, or a Basic header on either port) allowed per address in LOGIN_WINDOW
# seconds; then new tries from there are refused, unchecked, until old ones age out. Everyone together gets ten times
# as many (a forwarded address can be made up). A login that was right before keeps working (Paperback).
LOGIN_MAX_FAILURES = int(os.environ.get("LOGIN_MAX_FAILURES") or os.environ.get("CONSOLE_MAX_FAILURES") or "10")
LOGIN_WINDOW = 600
LOCKED = "Too many wrong logins. Try again in a few minutes."
CONSOLE = "/panelhouse"


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def private(path):
    """Only the owner may read it (where the file system allows: not every NAS share does)."""
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


# -- hub.db's layout

def _layout_1(db):
    """The first layout (v0.1.0). A database from before layouts were numbered has all or part of it."""
    db.execute("""CREATE TABLE IF NOT EXISTS people (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL, created REAL NOT NULL, removed REAL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS devices (
        id INTEGER PRIMARY KEY, person INTEGER NOT NULL REFERENCES people(id), name TEXT NOT NULL,
        token TEXT UNIQUE NOT NULL, created REAL NOT NULL, seen REAL, revoked REAL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS invites (
        code TEXT PRIMARY KEY, person INTEGER, role TEXT NOT NULL, name TEXT,
        created REAL NOT NULL, expires REAL NOT NULL, claimed REAL)""")
    db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")


# MIGRATIONS[n] takes hub.db from layout n to n + 1 (its PRAGMA user_version). To change the layout, add a step at
# the end; never change a step that has been released, since databases out there have already taken it.
MIGRATIONS = [_layout_1]
SCHEMA = len(MIGRATIONS)


def migrate(db, path):
    """Brings the database up to SCHEMA, each step whole or not at all. A copy is kept before the first step
    (hub.db.layout-N.bak, N = the layout it had). A database from a newer Panelhouse is refused, unchanged."""
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA:
        raise RuntimeError(
            f"{path} is from a newer Panelhouse (database layout {version}; this version knows up to {SCHEMA}). "
            f"Run the newer version again, or put back the copy it made before upgrading "
            f"({os.path.basename(path)}.layout-{SCHEMA}.bak) and lose what changed since.")
    if version == SCHEMA:
        return
    if path != ":memory:" and db.execute("SELECT count(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0]:
        copy = sqlite3.connect(f"{path}.layout-{version}.bak")
        private(f"{path}.layout-{version}.bak")
        db.backup(copy)
        copy.close()
    for step in range(version, SCHEMA):
        db.execute("BEGIN IMMEDIATE")
        try:
            MIGRATIONS[step](db)
            db.execute(f"PRAGMA user_version = {step + 1}")
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise


def address_of(handler):
    """Who's asking: Cloudflare's client address when it's in front, else the connection's."""
    return handler.headers.get("CF-Connecting-IP") or handler.client_address[0]


class Hub:
    """The people, devices and invites, in SQLite."""

    def __init__(self, path, admin_user, admin_password, clock=time.time):
        if os.path.dirname(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
        self.path = path
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        private(path)  # it holds the console's password hash and the devices' keys (hashed)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        # Suwayomi's own login (the environment's): the hub's way in upstream, and the admin login until one is set
        self.admin_user = admin_user
        self.admin_password = admin_password
        self.clock = clock
        self.seen = {}
        self.checked = {}  # sha256 of a Basic header that matched -> until when
        self.failures = {}  # address (and "*" for everyone) -> times of wrong admin logins
        with self.lock:
            self.db.execute("PRAGMA journal_mode = WAL")
            migrate(self.db, path)
            self.db.execute("INSERT OR IGNORE INTO people (id, name, role, created) VALUES (?, 'You', 'full', ?)",
                            (OWNER, self.clock()))
            # Signs the console's sessions; kept, so a restart doesn't sign everyone out
            self.db.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('session_key', ?)",
                            (secrets.token_hex(32),))
            self.session_key = bytes.fromhex(self.db.execute(
                "SELECT value FROM settings WHERE key = 'session_key'").fetchone()[0])
            self.db.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('instance', ?)", (secrets.token_hex(8),))
            self.settings = {r["key"]: r["value"] for r in self.db.execute("SELECT key, value FROM settings")}

    # -- copies

    def backup(self, keep=BACKUP_DAYS, folder=None):
        """Today's copy of the database (backups/hub-YYYY-MM-DD.db, whole even while in use), unless there is one;
        copies past the newest `keep` are removed. Returns the copy's path."""
        if self.path == ":memory:":
            return None
        folder = folder or os.path.join(os.path.dirname(os.path.abspath(self.path)), "backups")
        os.makedirs(folder, mode=0o700, exist_ok=True)
        copy = os.path.join(folder, time.strftime("hub-%Y-%m-%d.db", time.localtime(self.clock())))
        if not os.path.exists(copy):
            part = copy + ".part"
            target = sqlite3.connect(part)
            private(part)
            with self.lock:
                self.db.backup(target)
            target.close()
            os.replace(part, copy)
        dated = sorted(f for f in os.listdir(folder) if re.fullmatch(r"hub-\d{4}-\d{2}-\d{2}\.db", f))
        for old in dated[:-keep] if keep > 0 else []:
            os.remove(os.path.join(folder, old))
        return copy

    # -- settings (the console's, over the environment's)

    def setting(self, key, default=None):
        return self.settings.get(key, default)

    def set_setting(self, key, value):
        """None removes it (back to the environment's)."""
        with self.lock:
            if value is None:
                self.db.execute("DELETE FROM settings WHERE key = ?", (key,))
                self.settings.pop(key, None)
            else:
                self.db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, str(value)))
                self.settings[key] = str(value)

    # -- signing in

    @property
    def login_user(self):
        return self.setting("login_user") or self.admin_user

    def check_login(self, user, password):
        """The admin login: the one set on the console, or Suwayomi's own until then."""
        stored = self.setting("login_hash")
        if not stored:
            return hmac.compare_digest(user.encode(), self.admin_user.encode()) and \
                hmac.compare_digest(password.encode(), self.admin_password.encode())
        _, rounds, salt, digest = stored.split("$")
        mine = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(rounds)).hex()
        return hmac.compare_digest(user.encode(), self.login_user.encode()) and hmac.compare_digest(mine, digest)

    def set_login(self, user, password):
        """A new admin login (the console, Paperback). Every browser session and remembered check ends."""
        salt = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, LOGIN_ROUNDS).hex()
        self.set_setting("login_user", user)
        self.set_setting("login_hash", f"pbkdf2_sha256${LOGIN_ROUNDS}${salt.hex()}${digest}")
        with self.lock:
            self.checked.clear()

    def check_basic(self, header, address=None):
        """A Basic Authorization header: "admin" (the admin login), "wrong", "locked" (too many wrong logins lately:
        not checked), or None without one. Without an address there's no limit (tests, scripts).

        An address with too many wrong logins is refused everything, even a login it got right before: otherwise
        a remembered right login would answer while wrong ones are refused, and guessing could go on. When everyone
        together is over the limit (made-up addresses), a login already checked from the same address still works,
        so spreading guesses around can't lock the owner's Paperback out."""
        if not header or not header.startswith("Basic "):
            return None
        key = hashlib.sha256(f"{header}\n{address}".encode()).hexdigest()
        now = self.clock()
        if address is not None:
            with self.lock:
                if len(self._recent(address, now)) >= LOGIN_MAX_FAILURES:
                    return "locked"
        with self.lock:
            if self.checked.get(key, 0) > now:
                return "admin"
        if address is not None and self.login_locked(address):
            return "locked"
        try:
            user, _, password = base64.b64decode(header[6:]).decode("utf-8").partition(":")
            right = self.check_login(user, password)
        except (ValueError, UnicodeDecodeError):
            right = False
        if not right:
            if address is not None:
                self.login_failed(address)
            return "wrong"
        with self.lock:
            if len(self.checked) > 1000:
                self.checked.clear()
            self.checked[key] = now + LOGIN_CACHE
            if address is not None:
                self.failures.pop(address, None)
        return "admin"

    def is_admin(self, header, address=None):
        return self.check_basic(header, address) == "admin"

    def _recent(self, key, now):
        """With the lock held: key's wrong logins inside the window; a key without any is dropped."""
        times = [t for t in self.failures.get(key, ()) if t > now - LOGIN_WINDOW]
        if times:
            self.failures[key] = times
        else:
            self.failures.pop(key, None)
        return times

    def login_locked(self, address):
        now = self.clock()
        with self.lock:
            return len(self._recent(address, now)) >= LOGIN_MAX_FAILURES or \
                len(self._recent("*", now)) >= LOGIN_MAX_FAILURES * 10

    def login_failed(self, address):
        now = self.clock()
        with self.lock:
            for key in (address, "*"):
                self.failures.setdefault(key, []).append(now)
            if len(self.failures) > 10_000:  # many made-up addresses: keep only those inside the window
                for key in list(self.failures):
                    self._recent(key, now)

    # -- the console's browser sessions

    def _session_signature(self, expires):
        # The login is part of what's signed: changing the admin password ends every session
        secret = self.setting("login_hash") or self.admin_password
        login = hashlib.sha256(f"{self.login_user}:{secret}".encode()).hexdigest()
        return hmac.new(self.session_key, f"{expires}:{login}".encode(), hashlib.sha256).hexdigest()

    def new_session(self):
        """A cookie value that stands for the admin login for SESSION_DAYS."""
        expires = int(self.clock() + SESSION_DAYS * 86400)
        return f"{expires}.{self._session_signature(expires)}"

    def session_ok(self, value):
        expires, _, signature = (value or "").partition(".")
        if not expires.isdigit() or int(expires) < self.clock():
            return False
        return hmac.compare_digest(signature, self._session_signature(int(expires)))

    def csrf(self):
        """The token the console's forms carry."""
        return hmac.new(self.session_key, b"console-forms", hashlib.sha256).hexdigest()

    def who(self, header, address=None):
        """("admin", None) | ("full" or "guest", device id) | ("revoked", None) | ("locked", None) | (None, None).
        "locked": a Basic login from an address with too many wrong ones lately (see check_basic)."""
        basic = self.check_basic(header, address)
        if basic == "admin":
            return "admin", None
        if basic == "locked":
            return "locked", None
        if not header or not header.startswith("Bearer "):
            return None, None
        with self.lock:
            row = self.db.execute(
                "SELECT d.id, d.revoked, p.role, p.removed FROM devices d JOIN people p ON p.id = d.person "
                "WHERE d.token = ?", (token_hash(header[7:].strip()),)).fetchone()
            if not row:
                return None, None
            if row["revoked"] or row["removed"]:
                return "revoked", None
            now = self.clock()
            if now - self.seen.get(row["id"], 0) > SEEN_EVERY:
                self.seen[row["id"]] = now
                self.db.execute("UPDATE devices SET seen = ? WHERE id = ?", (now, row["id"]))
            return row["role"], row["id"]

    # -- invites

    def new_invite(self, role, person=None, name=None, minutes=10):
        """A one-use code: a new person (person None) with this role, or another device for `person`."""
        alphabet = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
        code = "".join(secrets.choice(alphabet) for _ in range(8))
        now = self.clock()
        with self.lock:
            self.db.execute("DELETE FROM invites WHERE expires < ?", (now - 86400,))
            self.db.execute("INSERT INTO invites (code, person, role, name, created, expires) VALUES (?, ?, ?, ?, ?, ?)",
                            (code, person, role, (name or "").strip() or None, now, now + minutes * 60))
        return code

    def invite_for(self, device, guest, minutes, name=None):
        """An invite made in the app by a device with full access: a new guest, or another device of the same
        person. Guests can't pass the server on (None): the owner adds a guest's devices on the console."""
        with self.lock:
            row = self.db.execute("SELECT p.id, p.role FROM devices d JOIN people p ON p.id = d.person WHERE d.id = ?",
                                  (device,)).fetchone()
        if not row or row["role"] != "full":
            return None
        if guest:
            return self.new_invite("guest", name=name, minutes=minutes)
        return self.new_invite(row["role"], person=row["id"], minutes=minutes)

    def invite_state(self, code):
        with self.lock:
            row = self.db.execute("SELECT expires, claimed FROM invites WHERE code = ?", (code,)).fetchone()
        if row and row["claimed"]:
            return "claimed"
        if not row or row["expires"] < self.clock():
            return "expired"
        return "waiting"

    def claim(self, code, device_name):
        """Turns an unused invite into a device (and its person, when the invite brings someone new): (role,
        person name, token), or None for a code that's unknown, used or expired."""
        code = (code or "").strip().upper().replace("-", "")
        now = self.clock()
        with self.lock:
            invite = self.db.execute("SELECT * FROM invites WHERE code = ?", (code,)).fetchone()
            if not invite or invite["claimed"] or invite["expires"] < now:
                return None
            self.db.execute("UPDATE invites SET claimed = ? WHERE code = ?", (now, code))
            person = invite["person"]
            if person is None:
                count = self.db.execute("SELECT COUNT(*) FROM people WHERE role = ?", (invite["role"],)).fetchone()[0]
                label = "Guest" if invite["role"] == "guest" else "Person"
                name = invite["name"] or f"{label} {count + 1}"
                person = self.db.execute("INSERT INTO people (name, role, created) VALUES (?, ?, ?)",
                                         (name, invite["role"], now)).lastrowid
            row = self.db.execute("SELECT name, role, removed FROM people WHERE id = ?", (person,)).fetchone()
            if not row or row["removed"]:
                return None
            token = secrets.token_urlsafe(32)
            self.db.execute("INSERT INTO devices (person, name, token, created, seen) VALUES (?, ?, ?, ?, ?)",
                            (person, (device_name or "Device")[:60], token_hash(token), now, now))
            return row["role"], row["name"], token

    def enroll(self, device_name, guest):
        """A device that has the admin login (from before accounts) trades it for its own token: the owner's
        devices join the owner, a guest's becomes a new guest. (role, person name, token)."""
        code = self.new_invite("guest" if guest else "full", person=None if guest else OWNER, minutes=1)
        return self.claim(code, device_name)

    # -- the admin page

    def people(self):
        """Everyone with their live devices and when they were last seen (two queries, for hundreds of people)."""
        with self.lock:
            people = [dict(r) for r in self.db.execute(
                "SELECT id, name, role, created FROM people WHERE removed IS NULL ORDER BY id")]
            devices = {}
            for r in self.db.execute(
                    "SELECT id, person, name, created, seen FROM devices WHERE revoked IS NULL ORDER BY id"):
                devices.setdefault(r["person"], []).append({k: r[k] for k in ("id", "name", "created", "seen")})
        for person in people:
            person["devices"] = devices.get(person["id"], [])
            person["seen"] = max((d["seen"] or 0 for d in person["devices"]), default=0)
        return people

    def rename(self, person, name):
        name = (name or "").strip()[:60]
        if name:
            with self.lock:
                self.db.execute("UPDATE people SET name = ? WHERE id = ?", (name, person))

    def revoke(self, device):
        with self.lock:
            self.db.execute("UPDATE devices SET revoked = ? WHERE id = ? AND revoked IS NULL", (self.clock(), device))

    def remove(self, person):
        if person == OWNER:
            return False
        now = self.clock()
        with self.lock:
            self.db.execute("UPDATE people SET removed = ? WHERE id = ? AND removed IS NULL", (now, person))
            self.db.execute("UPDATE devices SET revoked = ? WHERE person = ? AND revoked IS NULL", (now, person))
            self.db.execute("UPDATE invites SET expires = ? WHERE person = ? AND claimed IS NULL", (now, person))
        return True


# -- what guests may send

GRAPHQL_NUMBER = re.compile(r"-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?")


def graphql_tokens(document):
    """The document's tokens, by the GraphQL spec's lexical rules: ("name", text), ("punct", text) and ("value", None)
    for strings and numbers. White space, commas and comments are dropped. Strings, block strings and comments are
    read in one pass from the left, as the server reads them, so a quote inside a comment or a # inside a string
    can't hide anything. ValueError for anything the rules don't allow."""
    s, i, n, out = document, 0, len(document), []
    while i < n:
        c = s[i]
        if c in " \t\n\r,\ufeff":
            i += 1
        elif c == "#":  # to the end of the line (\n, \r or both)
            while i < n and s[i] not in "\n\r":
                i += 1
        elif s.startswith('"""', i):
            i += 3
            while not s.startswith('"""', i):
                if i >= n:
                    raise ValueError("a block string doesn't end")
                i += 4 if s.startswith('\\"""', i) else 1
            i += 3
            out.append(("value", None))
        elif c == '"':
            i += 1
            while i < n and s[i] != '"':
                if s[i] in "\n\r":
                    raise ValueError("a string runs past its line")
                i += 2 if s[i] == "\\" else 1
            if i >= n:
                raise ValueError("a string doesn't end")
            i += 1
            out.append(("value", None))
        elif s.startswith("...", i):
            out.append(("punct", "..."))
            i += 3
        elif c in "!$&()[]{}:=@|":
            out.append(("punct", c))
            i += 1
        elif c == "_" or ("a" <= c.lower() <= "z"):
            j = i + 1
            while j < n and (s[j] == "_" or "a" <= s[j].lower() <= "z" or "0" <= s[j] <= "9"):
                j += 1
            out.append(("name", s[i:j]))
            i = j
        elif c == "-" or "0" <= c <= "9":
            m = GRAPHQL_NUMBER.match(s, i)
            if not m:
                raise ValueError("not a number")
            out.append(("value", None))
            i = m.end()
        else:
            raise ValueError(f"unexpected {c!r}")
    return out


def top_level_mutations(document):
    """The fields asked for at the top level of the document's mutations (all of them, whichever one the request
    names); None when it has no mutation; a set holding "?" when it has a subscription, a fragment at a mutation's
    top level, or anything that can't be read with confidence."""
    try:
        tokens = graphql_tokens(document or "")
    except ValueError:
        return {"?"}
    closing = {"(": ")", "[": "]", "{": "}"}

    def after(i):
        """tokens[i] opens ( [ or {: the index past its match."""
        stack = []
        while i < len(tokens):
            kind, text = tokens[i]
            if kind == "punct" and text in closing:
                stack.append(closing[text])
            elif kind == "punct" and text in (")", "]", "}"):
                if not stack or stack.pop() != text:
                    raise ValueError("unbalanced")
                if not stack:
                    return i + 1
            i += 1
        raise ValueError("unbalanced")

    def name_at(i):
        if i >= len(tokens) or tokens[i][0] != "name":
            raise ValueError("a name was expected")
        return tokens[i][1]

    def past_directives(i):
        while i < len(tokens) and tokens[i] == ("punct", "@"):
            name_at(i + 1)
            i += 2
            if i < len(tokens) and tokens[i] == ("punct", "("):
                i = after(i)
        return i

    def top_fields(i, stop):
        """The field names of the selection set between tokens[i] and tokens[stop] (its braces left out)."""
        names = set()
        while i < stop:
            name = name_at(i)  # a fragment ("...") isn't a name: "?"
            i += 1
            if i < stop and tokens[i] == ("punct", ":"):  # an alias: the field follows
                name = name_at(i + 1)
                i += 2
            names.add(name)
            if i < stop and tokens[i] == ("punct", "("):
                i = after(i)
            i = past_directives(i)
            if i < stop and tokens[i] == ("punct", "{"):
                i = after(i)
        return names

    fields, mutation, i = set(), False, 0
    try:
        while i < len(tokens):
            if tokens[i] == ("punct", "{"):  # a query without a name
                i = after(i)
                continue
            keyword = name_at(i)
            i += 1
            if keyword == "fragment":  # fragment Name on Type @directives { ... }
                name_at(i)
                if name_at(i + 1) != "on":
                    raise ValueError("fragment without on")
                name_at(i + 2)
                i = past_directives(i + 3)
            elif keyword in ("query", "mutation", "subscription"):
                if i < len(tokens) and tokens[i][0] == "name":
                    i += 1
                if i < len(tokens) and tokens[i] == ("punct", "("):
                    i = after(i)
                i = past_directives(i)
                if keyword == "subscription":
                    return {"?"}
            else:
                raise ValueError(f"not an operation: {keyword}")
            if i >= len(tokens) or tokens[i] != ("punct", "{"):
                raise ValueError("a selection set was expected")
            end = after(i)
            if keyword == "mutation":
                mutation = True
                fields |= top_fields(i + 1, end - 1)
            i = end
    except ValueError:
        return {"?"}
    if not mutation:
        return None
    return fields or {"?"}


# Suwayomi's REST API changes things with plain GETs too (installing an extension, starting downloads) and serves
# backups, so devices get only the images the app shows. (An icon's name never starts with a dot: no "..".)
GUEST_GETS = re.compile(r"^/api/v1/(manga/\d+/(thumbnail|chapter/\d+/page/\d+)|extension/icon/(?!\.)[\w.-]+|source/\d+/icon)(\?.*)?$")


# Never for a device, guest or full access: Suwayomi's settings hold the admin login itself (and the database's,
# the proxy's, a sync key), a backup can carry those settings, and an uploaded extension runs on the server. Any
# document or variables that so much as name one of these is refused; the owner uses the admin login for them.
DEVICE_DENIED = (
    "authMode", "authUsername", "authPassword", "jwtAudience",
    "databaseType", "databaseUrl", "databaseUsername", "databasePassword",
    "socksProxyHost", "socksProxyUsername", "socksProxyPassword", "syncYomiApiKey", "syncYomiHost",
    "createBackup", "restoreBackup", "validateBackup", "restoreStatus", "installExternalExtension",
    "koSyncStatus", "connectKoSyncAccount", "logoutKoSyncAccount",
    "loginTrackerCredentials", "loginTrackerOAuth", "logoutTracker",
)
DENIED_PATTERN = re.compile(r"\b(" + "|".join(DEVICE_DENIED) + r")\b")
REQUEST_KEYS = {"query", "variables", "operationName"}


def device_may_send(role, method, path, body):
    """(allowed, message). Devices: covers, pages and icons; GraphQL as one JSON request in the app's shape
    ({"query": text, "variables": {...}}: no batches, no saved queries, nothing in the address) that names nothing
    on the owner-only list; guests also only the refresh mutations."""
    if method in ("GET", "HEAD"):
        return bool(GUEST_GETS.match(path)), "Not available to devices."
    # Exactly the address: a server may also read a query from the address, where nothing here would look
    if method != "POST" or path != "/api/graphql":
        return False, "Not available to devices."
    try:
        payload = json.loads(body or b"{}")
    except ValueError:
        return False, "Not available to devices."
    if not isinstance(payload, dict) or not set(payload) <= REQUEST_KEYS:
        return False, "Not available to devices."
    query, variables, operation = payload.get("query"), payload.get("variables"), payload.get("operationName")
    if not isinstance(query, str) or not query.strip() or not isinstance(variables, (dict, type(None))) \
            or not isinstance(operation, (str, type(None))):
        return False, "Not available to devices."
    named = " ".join([query, operation or "", json.dumps(variables or {}, ensure_ascii=False)])
    if DENIED_PATTERN.search(named):
        return False, "Only the server's owner can see or change that."
    if role == "guest":
        fields = top_level_mutations(query)
        if not (fields is None or fields <= GUEST_MUTATIONS):
            return False, "Guests can't change this server."
    return True, ""


def guest_may_send(method, path, body):
    return device_may_send("guest", method, path, body)[0]


def cookie(headers, name):
    for header in headers.get_all("Cookie") or []:
        for part in header.split(";"):
            key, _, value = part.strip().partition("=")
            if key == name:
                return value
    return None


def same_origin(headers):
    """A browser's request from a page on this address (or one that names no origin, as apps don't)."""
    origin = headers.get("Origin")
    if not origin:
        return True
    host = headers.get("X-Forwarded-Host") or headers.get("Host") or ""
    return urllib.parse.urlsplit(origin).netloc.lower() == host.lower()


def signed_in(hub, headers, address=None):
    """(role, device, by_session): the Authorization header first, then the console's session cookie."""
    role, device = hub.who(headers.get("Authorization"), address)
    if role in (None, "locked") and hub.session_ok(cookie(headers, SESSION_COOKIE)):
        return "admin", None, True
    return role, device, False


# -- the proxy on Suwayomi's port

class HubProxy(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    hub = None
    server_name = "Panelhouse"
    console = None  # console.Console: the sign-in page and the overview under CONSOLE

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        self.forward()

    do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = do_GET

    def refuse(self, status, message, headers=None):
        body = json.dumps({"error": message}).encode()
        self.send_response(status)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def redirect(self, where, headers=None):
        self.send_response(303)
        self.send_header("Location", where)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def respond(self, status, content_type, body, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def read_body(self):
        if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
            data = b""
            while True:
                size = int(self.rfile.readline().strip().split(b";")[0], 16)
                if size == 0:
                    self.rfile.readline()
                    return data
                data += self.rfile.read(size)
                self.rfile.readline()
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def forward(self):
        upgrade = self.headers.get("Upgrade", "").lower() == "websocket"
        # Read the body before any answer, refusals included: the connection is kept alive (Cloudflare, browsers),
        # and an unread body would be taken for the start of the next request.
        try:
            body = b"" if upgrade else self.read_body()
        except (ValueError, OSError):
            self.close_connection = True
            return self.refuse(400, "Unreadable request.")
        path = self.path.split("?")[0]
        if self.console and (path == CONSOLE or path.startswith(CONSOLE + "/")):
            return self.console.handle(self, body)
        role, _, by_session = signed_in(self.hub, self.headers, address_of(self))
        if role == "revoked":
            return self.refuse(403, REVOKED, {"X-Panelhouse-Access": "revoked"})
        if role == "locked":
            return self.refuse(429, LOCKED, {"Retry-After": str(LOGIN_WINDOW)})
        if role is None:
            if self.console and self.command in ("GET", "HEAD") and not upgrade \
                    and "text/html" in self.headers.get("Accept", ""):
                # A browser opening Suwayomi's page: the console's sign-in form, then back here
                return self.redirect(f"{CONSOLE}/login?next=" + urllib.parse.quote(self.path, safe=""))
            return self.refuse(401, "Sign in.", {"WWW-Authenticate": f'Basic realm="{self.server_name}", charset="UTF-8"'})
        if by_session and (upgrade or self.command not in ("GET", "HEAD", "OPTIONS")) and not same_origin(self.headers):
            self.close_connection = upgrade
            return self.refuse(403, "Not from another site.")
        if upgrade:
            if role != "admin":
                self.close_connection = True
                return self.refuse(403, "Not for devices.")
            return self.tunnel()
        allowed, reason = (True, "") if role == "admin" else device_may_send(role, self.command, self.path, body)
        if not allowed:
            message = json.dumps({"data": None, "errors": [{"message": reason}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(message)))
            self.end_headers()
            self.wfile.write(message)
            return
        upstream = urllib.parse.urlsplit(HUB_UPSTREAM)
        connection = http.client.HTTPConnection(upstream.hostname, upstream.port or 80, timeout=300)
        try:
            headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP_HEADERS}
            headers["Authorization"] = "Basic " + base64.b64encode(
                f"{self.hub.admin_user}:{self.hub.admin_password}".encode()).decode()
            headers["Host"] = upstream.netloc
            headers["X-Forwarded-For"] = address_of(self)
            if body or self.command in ("POST", "PUT", "PATCH"):
                headers["Content-Length"] = str(len(body))
            connection.request(self.command, self.path, body=body or None, headers=headers)
            response = connection.getresponse()
        except OSError:
            connection.close()
            return self.refuse(502, "Suwayomi isn't answering.")
        try:
            self.send_response(response.status, response.reason)
            for key, value in response.getheaders():
                if key.lower() not in HOP_HEADERS and key.lower() not in ("server", "date", "www-authenticate"):
                    self.send_header(key, value)
            no_body = self.command == "HEAD" or response.status in (204, 304) or 100 <= response.status < 200
            length = response.getheader("Content-Length")
            if no_body:
                self.send_header("Content-Length", length or "0")
                self.end_headers()
            elif length is not None and not response.chunked:
                self.send_header("Content-Length", length)
                self.end_headers()
                remaining = int(length)
                while remaining > 0:
                    chunk = response.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
            else:
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                while True:
                    chunk = response.read1(65536) if hasattr(response, "read1") else response.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                self.wfile.write(b"0\r\n\r\n")
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        finally:
            connection.close()

    def tunnel(self):
        """Suwayomi's web page uses a WebSocket (admin only): pass the bytes both ways."""
        upstream = urllib.parse.urlsplit(HUB_UPSTREAM)
        try:
            remote = socket.create_connection((upstream.hostname, upstream.port or 80), timeout=10)
        except OSError:
            return self.refuse(502, "Suwayomi isn't answering.")
        lines = [f"{self.command} {self.path} HTTP/1.1"]
        for key, value in self.headers.items():
            if key.lower() not in ("host", "authorization"):
                lines.append(f"{key}: {value}")
        lines.append(f"Host: {upstream.netloc}")
        lines.append("Authorization: Basic " + base64.b64encode(
            f"{self.hub.admin_user}:{self.hub.admin_password}".encode()).decode())
        remote.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        remote.settimeout(None)
        local = self.connection
        try:
            while True:
                ready, _, _ = select.select([local, remote], [], [], 600)
                if not ready:
                    break
                for sock in ready:
                    data = sock.recv(65536)
                    if not data:
                        return
                    (remote if sock is local else local).sendall(data)
        except OSError:
            pass
        finally:
            remote.close()
            self.close_connection = True


def serve(hub, server_name, console=None):
    handler = type("Proxy", (HubProxy,), {"hub": hub, "server_name": server_name, "console": console})
    server = ThreadingHTTPServer(("0.0.0.0", HUB_PORT), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
