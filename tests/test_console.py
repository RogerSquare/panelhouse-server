"""Local checks for the console (sign-in, sessions, redirects) and /connect/leave, against a fake Suwayomi.
python tests/test_console.py  (or pass the folder holding the server code)"""
import base64, http.client, json, os, sys, tempfile, threading, types, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UP, HUBP, FEEDP = 24999, 24567, 24580
os.environ.update(HUB_PORT=str(HUBP), HUB_UPSTREAM=f"http://127.0.0.1:{UP}", HUB_DB=os.path.join(tempfile.mkdtemp(), "h.db"),
                  SERVER_NAME="Test Shelf", PUBLIC_SERVER_PORT=str(HUBP), PUBLIC_FEED_PORT=str(FEEDP))
seg = types.ModuleType("segno")
class Q:
    def svg_inline(self, **k): return "<svg></svg>"
seg.make = lambda *a, **k: Q()
sys.modules["segno"] = seg
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import hub, connect, console

seen = []
class Upstream(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_GET(self):
        seen.append((self.path, self.headers.get("Authorization")))
        body = b"<!doctype html><title>Suwayomi</title>"
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); self.rfile.read(n)
        seen.append((self.path, self.headers.get("Authorization")))
        data = {"data": {"aboutServer": {"version": "v2.4.2373", "buildType": "Stable"}, "library": {"totalCount": 1234},
                         "installed": {"totalCount": 7}, "outdated": {"totalCount": 2}, "sources": {"totalCount": 9},
                         "downloaded": {"totalCount": 4567}, "downloadStatus": {"state": "STARTED", "queue": [{"state": "QUEUED"}] * 3},
                         "lastUpdateTimestamp": {"timestamp": "0"}}}
        body = json.dumps(data).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", UP), Upstream).serve_forever, daemon=True).start()

H = hub.Hub(os.environ["HUB_DB"], "tester", "s3cret")
connect.settings.hub = H
H.set_setting("setup_done", "1")  # these checks are about a server that's set up
# the duplicate check's history, as dedupe.py leaves it (oldest first)
DATA = tempfile.mkdtemp()
with open(os.path.join(DATA, "duplicates.json"), "w", encoding="utf-8") as f:
    json.dump([{"at": 1, "dryRun": True, "title": "Older <b>Series</b>", "kept": {"id": 1, "source": "Weeb Central", "chapters": 120},
                "removed": {"id": 2, "title": "Older", "source": "MangaDex", "chapters": 3}},
               {"at": 2, "dryRun": False, "title": "Newer Series", "kept": {"id": 3, "source": "MangaFire", "chapters": 1200},
                "removed": {"id": 4, "title": "Newer", "source": "MangaPill", "chapters": 40}}], f)
hub.serve(H, "Test Shelf", console.Console(H, data_dir=DATA))
class F(connect.ConnectRoutes, BaseHTTPRequestHandler):
    pairing = connect.Pairing(H)
    def do_GET(self):
        if not self.handle_connect_get(): self._send(404, "text/plain", b"no")
    def do_POST(self):
        if not self.handle_connect_post(): self._send(404, "text/plain", b"no")
    def log_message(self, *a): pass
threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", FEEDP), F).serve_forever, daemon=True).start()

def call(port, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    data = body if isinstance(body, (bytes, type(None))) else body.encode()
    c.request(method, path, body=data, headers={"Host": f"127.0.0.1:{port}", **(headers or {})})
    r = c.getresponse(); b = r.read().decode("utf-8", "replace"); c.close()
    return r.status, {k.lower(): v for k, v in r.getheaders()}, b

fails = []
def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {detail}"))
    if not ok: fails.append(name)

BROWSER = {"Accept": "text/html,application/xhtml+xml"}
ADMIN = {"Authorization": "Basic " + base64.b64encode(b"tester:s3cret").decode()}
FORM = {"Content-Type": "application/x-www-form-urlencoded"}
ORIGIN = {"Origin": f"http://127.0.0.1:{HUBP}"}

s, h, b = call(HUBP, "GET", "/", headers=BROWSER)
check("browser at / goes to sign-in", s == 303 and h["location"] == "/panelhouse/login?next=%2F", (s, h.get("location")))
s, h, b = call(HUBP, "POST", "/api/graphql", "{}", {"Content-Type": "application/json"})
check("an app without a login still gets the Basic challenge", s == 401 and "basic" in h.get("www-authenticate", "").lower(), (s, h))
s, h, b = call(HUBP, "GET", "/panelhouse/", headers=BROWSER)
check("console without a session goes to sign-in", s == 303 and h["location"].startswith("/panelhouse/login?next="), (s, h.get("location")))
s, h, b = call(HUBP, "GET", "/panelhouse/login?next=%2F", headers=BROWSER)
check("sign-in page is a form, no pop-up", s == 200 and 'name="password"' in b and "www-authenticate" not in h and 'value="/"' in b, (s, h))
s, h, b = call(HUBP, "GET", "/panelhouse/login?next=//evil.example/x", headers=BROWSER)
check("next can't leave the address", 'value="/panelhouse/"' in b)

s, h, b = call(HUBP, "POST", "/panelhouse/login", "username=tester&password=nope&next=%2F", {**FORM, **ORIGIN})
check("wrong password: the form again with a message", s == 401 and "Wrong username or password" in b and "set-cookie" not in h, (s, b[:200]))
s, h, b = call(HUBP, "POST", "/panelhouse/login", "username=tester&password=s3cret&next=%2F", {**FORM, "Origin": "http://evil.example"})
check("sign-in from another site refused", s == 403 and "set-cookie" not in h, s)
s, h, b = call(HUBP, "POST", "/panelhouse/login", "username=tester&password=s3cret&next=%2F", {**FORM, **ORIGIN})
cookie = h.get("set-cookie", "")
check("right password: a session and back to /", s == 303 and h["location"] == "/" and "HttpOnly" in cookie and "SameSite=Lax" in cookie
      and "Secure" not in cookie, (s, h))
SESSION = {"Cookie": cookie.split(";")[0]}

seen.clear()
s, h, b = call(HUBP, "GET", "/", headers={**BROWSER, **SESSION})
check("with the session, Suwayomi's page opens", s == 200 and "Suwayomi" in b, (s, b[:100]))
check("Suwayomi got the admin login", seen and seen[-1][1] == ADMIN["Authorization"], seen)
s, h, b = call(HUBP, "POST", "/api/graphql", "{}", {"Content-Type": "application/json", **SESSION, **ORIGIN})
check("Suwayomi's page can call the API", s == 200, s)
s, h, b = call(HUBP, "POST", "/api/graphql", "{}", {"Content-Type": "application/json", **SESSION, "Origin": "http://evil.example"})
check("another site can't use the session", s == 403, s)
s, h, b = call(HUBP, "GET", "/api/graphql", headers={**SESSION, "Upgrade": "websocket", "Connection": "Upgrade", "Origin": "http://evil.example"})
check("no WebSocket from another site", s == 403, s)

s, h, b = call(HUBP, "GET", "/panelhouse/", headers={**BROWSER, **SESSION})
check("overview: stats", s == 200 and "1,234" in b and 'title="2 with updates"' in b and "Running" in b and 'title="3 queued"' in b, b[:300])
import time as _t; _t.sleep(0.5)
s, h, b = call(HUBP, "GET", "/panelhouse/", headers={**BROWSER, **SESSION})
check("overview: saved chapters, counted in the background", '<span class="t">4,567</span>' in b, "no count")
check("overview: Open Suwayomi and shortcuts", 'href="/"' in b and "/browse?tab=extensions" in b and "/settings/backup" in b)
check("overview: a Duplicates row with the count", 'href="/panelhouse/duplicates"' in b and '<span class="n"><span><span class="t">2</span>' in b,
      "no row")
check("no Duplicates row when nothing was found", console.duplicates_row(0) == "")
s, h, b = call(HUBP, "GET", "/panelhouse/duplicates", headers=BROWSER)
check("duplicates: signed out goes to sign-in", s == 303 and "login" in h["location"], (s, h.get("location")))
s, h, b = call(HUBP, "GET", "/panelhouse/duplicates", headers={**BROWSER, **SESSION})
check("duplicates: the report, newest first", s == 200 and b.index("Newer Series") < b.index("Older") and "Would remove" in b
      and "Removed" in b and "1,200 ch" in b and "Report Only" in b and "DEDUPE_DRY_RUN" in b, (s, b[:200]))
check("duplicates: titles stay text", "<b>Series</b>" not in b and "Older &lt;b&gt;Series&lt;/b&gt;" in b)
check("duplicates: never cached", h.get("cache-control") == "no-store", h.get("cache-control"))
check("duplicates: automatic mode has no dry-run note", "DEDUPE_DRY_RUN" not in console.duplicates_page([], None, False, 0)
      and "No duplicates found" in console.duplicates_page([], None, False, 0))
# the release this is, and an Update button once GitHub has a newer one
s, h, b = call(HUBP, "GET", "/panelhouse/", headers={**BROWSER, **SESSION})
check("version: a dev build says so, and asks no one", 'class="t">Panelhouse dev<' in b and "iconbtn update" not in b, "version line")
page = lambda current, newest: console.overview_page(None, H.people(), "x", 0, ("", "", "", ""), None, 0, (current, newest))
check("version: a release links its notes", "/releases/tag/v0.2.0" in page("0.2.0", None))
check("version: a newer release shows Update", 'class="iconbtn update"' in page("0.2.0", "v0.10.0")
      and "Panelhouse 0.10.0 is out" in page("0.2.0", "v0.10.0"))
check("version: not for the same or an older one", "iconbtn update" not in page("0.2.0", "v0.2.0")
      and "iconbtn update" not in page("0.2.0", "v0.1.9") and "iconbtn update" not in page("dev", "v9.9.9"))
asked = []
C = console.Console(H, release="0.2.0", latest=lambda: asked.append(1) or "v0.3.0")
first = C.newest_release()
import time as _t; _t.sleep(0.3)
check("version: asked in the background, once", first is None and C.newest_release() == "v0.3.0" and len(asked) == 1, asked)
console.UPDATE_CHECK = False
check("version: UPDATE_CHECK=false never asks", console.Console(H, release="0.2.0", latest=lambda: asked.append(1)).newest_release() is None
      and len(asked) == 1)
console.UPDATE_CHECK = True
check("version: a dev build never asks", console.Console(H, release="dev", latest=lambda: asked.append(1)).newest_release() is None
      and len(asked) == 1)
s, h, b = call(HUBP, "GET", "/panelhouse/", headers={**BROWSER, **SESSION})  # the overview again, for the checks below
check("overview: people", 'data-person="1"' in b and f'href="/panelhouse/connect"' in b and 'data-open="invite"' in b)
check("overview: addresses", f"http://127.0.0.1:{HUBP}" in b and f"http://127.0.0.1:{FEEDP}" in b, "addresses")
check("overview never cached", h.get("cache-control") == "no-store", h.get("cache-control"))
check("a tab icon", '<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,' in b)
csrf = b.split('name="csrf" value="')[1].split('"')[0]

s, h, b = call(HUBP, "GET", "/panelhouse/connect", headers={**BROWSER, **SESSION})
link = b.split('class="pill primary wide" href="')[1].split('"')[0] if s == 200 else ""
q = urllib.parse.parse_qs(urllib.parse.urlsplit(link.replace("&amp;", "&")).query)
check("QR page: the link has this server and its feed", q.get("server") == [f"http://127.0.0.1:{HUBP}"] and q.get("feed") == [f"http://127.0.0.1:{FEEDP}"], q)
code = q.get("claim", [""])[0]
s, h, b = call(HUBP, "GET", "/panelhouse/status?code=" + code, headers=SESSION)
check("QR page's status", json.loads(b)["state"] == "waiting", b)

s, h, b = call(HUBP, "GET", "/panelhouse/connect?guest=1", headers={**BROWSER, **SESSION})
check("a guest code always goes through Invite (a name)", s == 303 and h["location"] == "/panelhouse/?invite=1", (s, h.get("location")))
s, h, b = call(HUBP, "POST", "/panelhouse/action", f"csrf={csrf}&action=invite&role=guest&name=+", {**FORM, **SESSION, **ORIGIN})
check("an invite without a name asks again", s == 303 and h["location"] == "/panelhouse/?invite=1", (s, h.get("location")))
s, h, b = call(FEEDP, "POST", "/connect/invite", json.dumps({"guest": True, "name": "Sam"}), {"Content-Type": "application/json", **ADMIN})
sam = json.loads(b)["code"]
call(FEEDP, "POST", "/connect/claim", json.dumps({"code": sam, "device": "Sam's Phone"}))
check("the app's invite can name the guest", any(p["name"] == "Sam" for p in H.people()), [p["name"] for p in H.people()])
s, h, b = call(HUBP, "POST", "/panelhouse/action", "action=invite&role=guest&name=Pat", {**FORM, **SESSION, **ORIGIN})
check("action without the form token refused", s == 403, s)
s, h, b = call(HUBP, "POST", "/panelhouse/action", f"csrf={csrf}&action=invite&role=guest&name=Pat", {**FORM, **SESSION, **ORIGIN})
check("invite makes a QR", s == 200 and "Open in Panelhouse" in b, s)
gcode = urllib.parse.parse_qs(urllib.parse.urlsplit(b.split('class="pill primary wide" href="')[1].split('"')[0].replace("&amp;", "&")).query)["claim"][0]
check("invite page names who it's for", "<h2>Pat</h2>" in b and 'class="chip guest"' in b)
s, h, b = call(FEEDP, "POST", "/connect/claim", json.dumps({"code": gcode, "device": "Pat's iPad');alert(1);//<b>x"}))
guest = json.loads(b)
GUEST = {"Authorization": "Bearer " + guest["token"]}
check("guest claims", s == 200 and guest["role"] == "guest", b)

s, h, b = call(HUBP, "GET", "/panelhouse/", headers={**BROWSER, **GUEST})
check("a device can't open the console", s == 303 and "login" in h["location"], (s, h.get("location")))
s, h, b = call(HUBP, "POST", "/panelhouse/action", f"csrf={csrf}&action=remove&person=1", {**FORM, **GUEST})
check("a device can't act", s == 401, s)
s, h, b = call(HUBP, "GET", "/panelhouse/", headers=ADMIN)
check("the admin login works too (scripts)", s == 200 and "Pat" in b and "Pat&#x27;s iPad" in b, s)
check("a device name stays text: no onsubmit, no tags", "onsubmit" not in b and "<b>x" not in b and "&lt;b&gt;x" in b, "escaped?")
check("no text sits bare inside a link", all(seg.split("</a>")[0].count("<span") >= 0 for seg in b.split("<a ")[1:]))

s, h, b = call(FEEDP, "GET", "/admin", headers=BROWSER)
check("feed /admin goes to the console", s == 303 and h["location"] == f"http://127.0.0.1:{HUBP}/panelhouse/", h.get("location"))
s, h, b = call(FEEDP, "GET", "/connect?guest=1", headers=BROWSER)
check("feed /connect goes to the console's QR", s == 303 and h["location"] == f"http://127.0.0.1:{HUBP}/panelhouse/connect?guest=1", h.get("location"))

s, h, b = call(FEEDP, "POST", "/connect/invite", json.dumps({"guest": True}), {"Content-Type": "application/json", **GUEST})
check("a guest's device can't share the server", s == 403 and "Guests" in b, (s, b))
s, h, b = call(FEEDP, "POST", "/connect/invite", json.dumps({"guest": False}), {"Content-Type": "application/json", **GUEST})
check("not even another device of their own", s == 403, s)
# the people list at scale: row buttons on the shared form, and bulk remove
made = [H.claim(H.new_invite("guest", name=f"Bulk {i}"), f"Phone {i}") for i in range(150)]
s, h, b = call(HUBP, "GET", "/panelhouse/", headers={**BROWSER, **SESSION})
check("150 more people render", s == 200 and b.count('class="prow"') == len(H.people()), (s, b.count('class="prow"')))
check("a hundred-plus page stays light", len(b) < 700_000, len(b))
ids = [p["id"] for p in H.people() if p["name"].startswith("Bulk ")]
dev = [p for p in H.people() if p["name"] == "Bulk 0"][0]["devices"][0]["id"]
s, h, b = call(HUBP, "POST", "/panelhouse/action", f"csrf={csrf}&do=revoke:{dev}", {**FORM, **SESSION, **ORIGIN})
check("a row's Revoke (shared form)", s == 303 and [p for p in H.people() if p["name"] == "Bulk 0"][0]["devices"] == [], s)
form = f"csrf={csrf}&action=remove_many&person=1&" + "&".join(f"person={i}" for i in ids[:149])
s, h, b = call(HUBP, "POST", "/panelhouse/action", form, {**FORM, **SESSION, **ORIGIN})
left = [p["name"] for p in H.people() if p["name"].startswith("Bulk ")]
check("bulk remove: 149 gone, the owner stays", s == 303 and left == ["Bulk 149"] and any(p["id"] == 1 for p in H.people()), (s, left[:3]))
s, h, b = call(HUBP, "POST", "/panelhouse/action", f"csrf={csrf}&do=remove:{ids[149]}", {**FORM, **SESSION, **ORIGIN})
check("a row's Remove (shared form)", not any(p["name"] == "Bulk 149" for p in H.people()), s)
# wrong admin logins: one limit per address, shared by the hub, the console's form and the feed
JSONH = {"Content-Type": "application/json"}
WRONG = {"Authorization": "Basic " + base64.b64encode(b"tester:guess").decode()}
AT = lambda ip: {"CF-Connecting-IP": ip}
codes = [call(HUBP, "POST", "/api/graphql", "{}", {**JSONH, **WRONG, **AT("203.0.113.7")})[0] for _ in range(10)]
check("ten wrong Basic logins are each refused", codes == [401] * 10, codes)
s, h, b = call(HUBP, "POST", "/api/graphql", "{}", {**JSONH, **WRONG, **AT("203.0.113.7")})
check("then that address is locked out", s == 429 and h.get("retry-after") == "600" and "Too many" in b, (s, h))
s, h, b = call(HUBP, "POST", "/api/graphql", "{}", {**JSONH, **ADMIN, **AT("203.0.113.7")})
check("even the right login, from there", s == 429, s)
s, h, b = call(HUBP, "POST", "/panelhouse/login", "username=tester&password=s3cret", {**FORM, **ORIGIN, **AT("203.0.113.7")})
check("and the console's form, from there (one count)", s == 429 and "Too many tries" in b and "set-cookie" not in h, s)
s, h, b = call(FEEDP, "GET", "/connect/addresses", headers={**ADMIN, **AT("203.0.113.7")})
check("and the feed's routes, from there", s == 429 and h.get("retry-after") == "600", s)
s, h, b = call(HUBP, "POST", "/api/graphql", "{}", {**JSONH, **ADMIN, **AT("203.0.113.8")})
check("another address signs in", s == 200, s)
s, h, b = call(HUBP, "POST", "/api/graphql", "{}", {**JSONH, **GUEST, **AT("203.0.113.7")})
check("a device's key works from a locked address (keys aren't guessed)", s == 200, s)
s, h, b = call(HUBP, "GET", "/panelhouse/", headers={**BROWSER, **SESSION, **AT("203.0.113.7")})
check("so does a console session", s == 200, s)
for _ in range(10):
    call(FEEDP, "POST", "/connect/invite", json.dumps({"guest": True}), {**JSONH, **WRONG, **AT("203.0.113.9")})
s, h, b = call(FEEDP, "POST", "/connect/invite", json.dumps({"guest": True}), {**JSONH, **ADMIN, **AT("203.0.113.9")})
check("wrong logins on the feed count too", s == 429, (s, b))
s, h, b = call(HUBP, "POST", "/api/graphql", "{}", {**JSONH, **ADMIN, **AT("203.0.113.9")})
check("and lock the hub for that address", s == 429, s)

s, h, b = call(FEEDP, "POST", "/connect/leave", "{}", {"Content-Type": "application/json", **ADMIN})
check("the admin login can't leave", s == 400, s)
s, h, b = call(FEEDP, "POST", "/connect/leave", "{}", {"Content-Type": "application/json", **GUEST})
check("a device leaves", s == 200, (s, b))
s, h, b = call(HUBP, "POST", "/api/graphql", "{}", {"Content-Type": "application/json", **GUEST})
check("after leaving, its token is done", s == 403 and h.get("x-panelhouse-access") == "revoked", s)
pat = [p for p in H.people() if p["name"] == "Pat"][0]
check("and it's off the list", pat["devices"] == [], pat)

s, h, b = call(HUBP, "GET", "/panelhouse/logout", headers=SESSION)
check("sign out clears the cookie", s == 303 and "Max-Age=0" in h.get("set-cookie", ""), h)
s, h, b = call(HUBP, "GET", "/panelhouse/", headers={**BROWSER, **SESSION, "X-Forwarded-Proto": "https"})
check("(the old cookie itself still verifies until it expires; the browser drops it)", s == 200, s)

H2 = hub.Hub(os.environ["HUB_DB"], "tester", "changed")
check("a new admin password ends sessions", not H2.session_ok(SESSION["Cookie"].split("=", 1)[1]))
check("sessions survive a restart", hub.Hub(os.environ["HUB_DB"], "tester", "s3cret").session_ok(SESSION["Cookie"].split("=", 1)[1]))

s, h, b = call(HUBP, "POST", "/panelhouse/login", "username=tester&password=s3cret&next=%2F", {**FORM, **ORIGIN, "X-Forwarded-Proto": "https"})
check("over https the cookie is Secure", "Secure" in h.get("set-cookie", ""), h.get("set-cookie"))
for i in range(10):
    call(HUBP, "POST", "/panelhouse/login", "username=tester&password=x", {**FORM, **ORIGIN})
s, h, b = call(HUBP, "POST", "/panelhouse/login", "username=tester&password=s3cret", {**FORM, **ORIGIN})
check("ten wrong tries lock the form for a while", s == 429 and "set-cookie" not in h, s)
s, h, b = call(HUBP, "POST", "/api/graphql", "{}", {"Content-Type": "application/json", **ADMIN})
check("the locked address loses even a login it had right before", s == 429, s)
s, h, b = call(HUBP, "POST", "/api/graphql", "{}", {"Content-Type": "application/json", **ADMIN, "CF-Connecting-IP": "192.0.2.10"})
check("Paperback elsewhere is unaffected", s == 200, s)

# keep-alive: a refused console request with a body, then a normal one on the same connection
c = http.client.HTTPConnection("127.0.0.1", HUBP, timeout=10)
c.request("POST", "/panelhouse/action", body=b"csrf=x&action=remove&person=1", headers={**FORM, "CF-Connecting-IP": "192.0.2.11"})
r = c.getresponse(); r.read()
c.request("POST", "/api/graphql", body=b"{}", headers={"Content-Type": "application/json", **ADMIN, "CF-Connecting-IP": "192.0.2.11"})
r2 = c.getresponse(); r2.read(); c.close()
check("keep-alive survives a refusal", r.status == 401 and r2.status == 200, (r.status, r2.status))

# everyone together over the limit (made-up addresses), on a clock of our own
T = [1000.0]
HL = hub.Hub(os.path.join(tempfile.mkdtemp(), "l.db"), "tester", "s3cret", clock=lambda: T[0])
RIGHT, BAD = ADMIN["Authorization"], WRONG["Authorization"]
check("limit: a right login from home", HL.check_basic(RIGHT, "10.0.0.5") == "admin")
results = [HL.check_basic(BAD, f"198.51.100.{i % 50}") for i in range(100)]
check("limit: 100 wrong ones spread over 50 addresses", results == ["wrong"] * 100, set(results))
check("limit: then a new address is refused, even with the right login", HL.check_basic(RIGHT, "10.0.0.6") == "locked")
check("limit: wrong ones aren't even checked", HL.check_basic(BAD, "10.0.0.8") == "locked")
check("limit: a login already checked from home keeps working", HL.check_basic(RIGHT, "10.0.0.5") == "admin")
T[0] += 601
check("limit: after ten minutes, new addresses sign in again", HL.check_basic(RIGHT, "10.0.0.6") == "admin")
for _ in range(10):
    HL.check_basic(BAD, "10.0.0.6")
check("limit: an address's own wrong ones end its remembered login", HL.check_basic(RIGHT, "10.0.0.6") == "locked")
check("limit: no address, no limit (scripts, tests)", HL.check_basic(RIGHT) == "admin" and HL.check_basic(BAD) == "wrong")
check("limit: not Basic, not counted", HL.check_basic("Bearer x", "10.0.0.9") is None and HL.check_basic(None) is None)

print("\n%d failed" % len(fails) if fails else "\nall passed")
sys.exit(1 if fails else 0)
