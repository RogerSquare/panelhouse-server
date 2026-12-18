"""Checks against a real Suwayomi: every document the app sends is still valid for this version, and the hub's rules
hold with the real server behind it. Point it at a NEW, empty Suwayomi with basic_auth (CI starts the version
compose.yaml pins); it refuses one with a library or extension repositories, so it can't touch a server in use.

    SUWAYOMI_URL=http://127.0.0.1:4567 AUTH_USERNAME=... AUTH_PASSWORD=... python tests/test_live.py

Without SUWAYOMI_URL it skips."""
import base64, http.client, json, os, sys, tempfile, threading, time, types, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

if not os.environ.get("SUWAYOMI_URL"):
    print("skipped: no SUWAYOMI_URL")
    sys.exit(0)

HUBP, FEEDP = 27567, 27580
UPSTREAM = os.environ["SUWAYOMI_URL"].rstrip("/")
os.environ.update(HUB_PORT=str(HUBP), HUB_UPSTREAM=UPSTREAM, HUB_DB=os.path.join(tempfile.mkdtemp(), "h.db"),
                  SERVER_NAME="Live Check", PUBLIC_SERVER_PORT=str(HUBP), PUBLIC_FEED_PORT=str(FEEDP))
seg = types.ModuleType("segno")
seg.make = lambda *a, **k: None
sys.modules["segno"] = seg
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "..", "src"))
sys.path.insert(0, here)
import hub, connect, console  # noqa: E402
from app_queries import APP_QUERIES, FULL_ONLY, GUEST_OK, VARIABLES  # noqa: E402

USER, PASSWORD = os.environ["AUTH_USERNAME"], os.environ["AUTH_PASSWORD"]
ADMIN = {"Authorization": "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()}
JSONH = {"Content-Type": "application/json"}

H = hub.Hub(os.environ["HUB_DB"], USER, PASSWORD)
connect.settings.hub = H
H.set_setting("setup_done", "1")
hub.serve(H, "Live Check", console.Console(H))


class Feed(connect.ConnectRoutes, BaseHTTPRequestHandler):
    pairing = connect.Pairing(H)

    def do_GET(self):
        if not self.handle_connect_get():
            self._send(404, "text/plain", b"no")

    def do_POST(self):
        if not self.handle_connect_post():
            self._send(404, "text/plain", b"no")

    def log_message(self, *a):
        pass


threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", FEEDP), Feed).serve_forever, daemon=True).start()


def call(port, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
    data = body if isinstance(body, (bytes, type(None))) else body.encode()
    c.request(method, path, body=data, headers=headers or {})
    r = c.getresponse()
    b = r.read().decode("utf-8", "replace")
    c.close()
    return r.status, {k.lower(): v for k, v in r.getheaders()}, b


def gql(document, variables=None, headers=ADMIN, **extra):
    body = json.dumps({"query": document, "variables": variables or {}, **extra})
    s, h, b = call(HUBP, "POST", "/api/graphql", body, {**JSONH, **headers})
    try:
        return s, json.loads(b)
    except ValueError:
        return s, {"raw": b[:200]}


def not_valid(answer):
    """The errors that mean the document doesn't fit this Suwayomi's schema (not ones from running it)."""
    out = []
    for e in answer.get("errors") or []:
        kind = (e.get("extensions") or {}).get("classification", "")
        message = e.get("message", "")
        if kind in ("ValidationError", "InvalidSyntax") or message.startswith(("Validation error", "Invalid syntax")):
            out.append(message[:160])
    return out


def refused(answer):
    return " ".join(e.get("message", "") for e in answer.get("errors") or [])


fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {detail}"))
    if not ok:
        fails.append(name)


# Suwayomi up (a first start takes a while)
deadline = time.time() + 300
while True:
    try:
        s, answer = gql("{ aboutServer { name version } }")
        if s == 200 and "data" in answer:
            break
    except OSError:
        pass
    if time.time() > deadline:
        print("Suwayomi didn't answer in 5 minutes")
        sys.exit(1)
    time.sleep(3)
version = answer["data"]["aboutServer"]["version"]
print(f"Suwayomi {version} at {UPSTREAM}")
want = os.environ.get("EXPECT_SUWAYOMI_VERSION")
check("the version compose.yaml pins", not want or version == want, (version, want))

s, answer = gql("{ mangas(condition: { inLibrary: true }) { totalCount } settings { extensionRepos } }")
library, repos = answer["data"]["mangas"]["totalCount"], answer["data"]["settings"]["extensionRepos"]
if library or repos:
    print(f"refusing: this Suwayomi is in use ({library} series, {len(repos)} repositories). Use a new, empty one.")
    sys.exit(1)

# 1. Every document the app sends still fits this Suwayomi
for name, document in {**APP_QUERIES, **GUEST_OK, **FULL_ONLY}.items():
    s, answer = gql(document, VARIABLES.get(name))
    check(f"schema: {name}", s == 200 and not not_valid(answer), (s, not_valid(answer) or answer.get("raw")))


# 2. Devices, added the way the app adds them
def device(role):
    code = H.new_invite("guest", name="Live Guest") if role == "guest" else H.new_invite("full", person=hub.OWNER)
    s, h, b = call(FEEDP, "POST", "/connect/claim", json.dumps({"code": code, "device": f"Live {role}"}), JSONH)
    token = json.loads(b)["token"]
    return {"Authorization": "Bearer " + token}


GUEST, FULL = device("guest"), device("full")

for name, document in {**APP_QUERIES, **GUEST_OK}.items():
    s, answer = gql(document, VARIABLES.get(name), GUEST)
    check(f"guest: {name}", s == 200 and "Guests can't" not in refused(answer) and "owner" not in refused(answer)
          and not not_valid(answer), (s, refused(answer)[:160]))
for name, document in FULL_ONLY.items():
    s, answer = gql(document, VARIABLES.get(name), GUEST)
    check(f"guest refused: {name}", "Guests can't change this server" in refused(answer), refused(answer)[:160])
for name, document in {**APP_QUERIES, **GUEST_OK, **FULL_ONLY}.items():
    s, answer = gql(document, VARIABLES.get(name), FULL)
    check(f"full access: {name}", s == 200 and "owner" not in refused(answer) and "Guests" not in refused(answer)
          and not not_valid(answer), (s, refused(answer)[:160]))

MARK = "https://example.invalid/live-check.json"
sneaky = ('query A { aboutServer { name } } # "\n'
          'mutation B { setSettings(input: { settings: { extensionRepos: ["%s"] } }) { clientMutationId } } # "\n' % MARK)
s, answer = gql(sneaky, None, GUEST, operationName="B")
check("guest: a mutation behind a comment is refused", "Guests can't change this server" in refused(answer), refused(answer))
s, answer = gql("{ settings { extensionRepos } }")
check("and the server is unchanged", MARK not in answer["data"]["settings"]["extensionRepos"], answer)

for who, headers in (("guest", GUEST), ("full access", FULL)):
    s, answer = gql("{ settings { authUsername authPassword } }", None, headers)
    check(f"{who}: the admin login stays hidden", "owner" in refused(answer) and PASSWORD not in json.dumps(answer), answer)
    s, h, b = call(HUBP, "GET", "/api/v1/backup/export/file", headers=headers)
    check(f"{who}: no backup download", "Not available to devices" in b and PASSWORD not in b, (s, b[:120]))
    s, h, b = call(HUBP, "GET", "/api/graphql", headers={**headers, "Upgrade": "websocket", "Connection": "Upgrade"})
    check(f"{who}: no WebSocket", s == 403, s)

s, answer = gql("{ settings { authUsername } }")
check("the admin login still reads everything", answer.get("data", {}).get("settings", {}).get("authUsername") == USER, answer)

# 3. A removed device is shut out at once
device_id = H.who(FULL["Authorization"])[1]
H.revoke(device_id)
s, h, b = call(HUBP, "POST", "/api/graphql", json.dumps({"query": "{ aboutServer { name } }"}), {**JSONH, **FULL})
check("a revoked device: 403", s == 403 and h.get("x-panelhouse-access") == "revoked", (s, h.get("x-panelhouse-access")))

print("\n%d failed" % len(fails) if fails else "\nall passed")
sys.exit(1 if fails else 0)
