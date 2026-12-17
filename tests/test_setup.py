"""Local checks for the first-time setup (walkthrough.py) against a fake Suwayomi.
python tests/test_setup.py  (or pass the folder holding the server code)"""
import base64, http.client, json, os, sys, tempfile, threading, types, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UP, HUBP, FEEDP, OTHER = 25999, 25567, 25580, 25600
os.environ.update(HUB_PORT=str(HUBP), HUB_UPSTREAM=f"http://127.0.0.1:{UP}", HUB_DB=os.path.join(tempfile.mkdtemp(), "h.db"),
                  SERVER_NAME="Test Shelf", PUBLIC_SERVER_PORT=str(HUBP), PUBLIC_FEED_PORT=str(FEEDP))
seg = types.ModuleType("segno")
class Q:
    def svg_inline(self, **k): return "<svg></svg>"
seg.make = lambda *a, **k: Q()
sys.modules["segno"] = seg
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import hub, connect, console

stores = []
logins = []
class Upstream(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def answer(self, data):
        body = json.dumps(data).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); req = json.loads(self.rfile.read(n) or b"{}")
        logins.append(self.headers.get("Authorization"))
        q, v = req.get("query", ""), req.get("variables") or {}
        if "addExtensionStore" in q:
            stores.append(v["url"]); return self.answer({"data": {"addExtensionStore": {"clientMutationId": None}}})
        if "removeExtensionStore" in q:
            stores.remove(v["url"]); return self.answer({"data": {"removeExtensionStore": {"clientMutationId": None}}})
        if "extensionStores" in q:
            return self.answer({"data": {"extensionStores": {"nodes": [{"name": "Repo", "indexUrl": u} for u in stores]}}})
        return self.answer({"data": {"aboutServer": {"version": "v2.4"}}})
    do_GET = do_POST
threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", UP), Upstream).serve_forever, daemon=True).start()

class Other(BaseHTTPRequestHandler):  # a different Panelhouse: the wrong server for an address check
    def log_message(self, *a): pass
    def do_GET(self):
        body = b'{"panelhouse": "someone-else"}'
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", OTHER), Other).serve_forever, daemon=True).start()

H = hub.Hub(os.environ["HUB_DB"], "tester", "s3cret")
connect.settings.hub = H
hub.serve(H, "Test Shelf", console.Console(H))
class F(connect.ConnectRoutes, BaseHTTPRequestHandler):
    pairing = connect.Pairing(H)
    def do_GET(self):
        if not self.handle_connect_get(): self._send(404, "text/plain", b"no")
    def do_POST(self):
        if not self.handle_connect_post(): self._send(404, "text/plain", b"no")
    def log_message(self, *a): pass
threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", FEEDP), F).serve_forever, daemon=True).start()

def call(port, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    c.request(method, path, body=body.encode() if isinstance(body, str) else body, headers={"Host": f"127.0.0.1:{port}", **(headers or {})})
    r = c.getresponse(); b = r.read().decode("utf-8", "replace"); c.close()
    return r.status, {k.lower(): v for k, v in r.getheaders()}, b

fails = []
def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {detail}"))
    if not ok: fails.append(name)

BROWSER = {"Accept": "text/html"}
FORM = {"Content-Type": "application/x-www-form-urlencoded"}
ORIGIN = {"Origin": f"http://127.0.0.1:{HUBP}"}
basic = lambda u, p: {"Authorization": "Basic " + base64.b64encode(f"{u}:{p}".encode()).decode()}
form = lambda **kw: urllib.parse.urlencode({"csrf": H.csrf(), **kw})

s, h, b = call(HUBP, "GET", "/panelhouse/setup/name", headers=BROWSER)
check("signed out: setup goes to sign-in", s == 303 and "/panelhouse/login" in h["location"], (s, h.get("location")))
s, h, b = call(HUBP, "GET", "/panelhouse/ping")
check("ping answers without a login", s == 200 and json.loads(b)["panelhouse"] == H.setting("instance"), b)
s, h, b = call(FEEDP, "GET", "/connect/ping")
check("the feed's ping too", s == 200 and json.loads(b)["panelhouse"] == H.setting("instance"), b)

s, h, b = call(HUBP, "POST", "/panelhouse/login", "username=tester&password=s3cret&next=%2Fpanelhouse%2F", {**FORM, **ORIGIN})
SESSION = {"Cookie": h["set-cookie"].split(";")[0]}
s, h, b = call(HUBP, "GET", "/panelhouse/", headers={**BROWSER, **SESSION})
check("a new server opens on the setup", s == 303 and h["location"] == "/panelhouse/setup", (s, h.get("location")))
s, h, b = call(HUBP, "GET", "/panelhouse/setup", headers={**BROWSER, **SESSION})
check("which starts at Name", s == 303 and h["location"] == "/panelhouse/setup/name", h.get("location"))

s, h, b = call(HUBP, "GET", "/panelhouse/setup/name", headers={**BROWSER, **SESSION})
check("Name: a field with the current name", s == 200 and 'value="Test Shelf"' in b and 'class="steps"' in b, s)
s, h, b = call(HUBP, "POST", "/panelhouse/setup/name", form(name="   "), {**FORM, **SESSION, **ORIGIN})
check("Name: empty refused", s == 400 and "Give it a name" in b, s)
s, h, b = call(HUBP, "POST", "/panelhouse/setup/name", "csrf=bad&name=X", {**FORM, **SESSION, **ORIGIN})
check("a step needs the form token", s == 403, s)
s, h, b = call(HUBP, "POST", "/panelhouse/setup/name", form(name="  Shelf   Two "), {**FORM, **SESSION, **ORIGIN})
check("Name: saved, on to Password", s == 303 and h["location"] == "/panelhouse/setup/password" and connect.settings.name == "Shelf Two",
      (s, h.get("location"), connect.settings.name))
check("the app's links carry the new name", "name=Shelf%20Two" in connect.app_link("http://a", "http://b", "CODE", False))

s, h, b = call(HUBP, "POST", "/panelhouse/setup/password", form(user="owner", password="short", again="short"), {**FORM, **SESSION, **ORIGIN})
check("Password: too short refused", s == 400 and "at least" in b, s)
s, h, b = call(HUBP, "POST", "/panelhouse/setup/password", form(user="owner", password="long enough 1", again="long enough 2"), {**FORM, **SESSION, **ORIGIN})
check("Password: mismatch refused", s == 400 and "match" in b, s)
s, h, b = call(HUBP, "POST", "/panelhouse/setup/password", form(user="owner", password="a new secret!", again="a new secret!"), {**FORM, **SESSION, **ORIGIN})
check("Password: changed, a fresh session", s == 303 and h["location"] == "/panelhouse/setup/away" and "panelhouse_session=" in h.get("set-cookie", ""), (s, h))
NEW = {"Cookie": h["set-cookie"].split(";")[0]}
s, h, b = call(HUBP, "GET", "/panelhouse/setup/away", headers={**BROWSER, **SESSION})
check("the old session ended", s == 303 and "login" in h["location"], (s, h.get("location")))
s, h, b = call(HUBP, "GET", "/panelhouse/setup/away", headers={**BROWSER, **NEW})
check("the new one works", s == 200 and "Away from Home" in b, s)
logins.clear()
s, h, b = call(HUBP, "POST", "/api/graphql", "{}", {"Content-Type": "application/json", **basic("tester", "s3cret")})
check("the old login stops working (Paperback)", s == 401, s)
s, h, b = call(HUBP, "POST", "/api/graphql", "{}", {"Content-Type": "application/json", **basic("owner", "a new secret!")})
check("the new login works (Paperback)", s == 200, s)
check("Suwayomi still gets its own login", logins and logins[-1] == basic("tester", "s3cret")["Authorization"], logins[-1:])
s, h, b = call(HUBP, "POST", "/panelhouse/login", "username=owner&password=a+new+secret%21", {**FORM, **ORIGIN})
check("the console signs in with it", s == 303 and "set-cookie" in h, s)
H2 = hub.Hub(os.environ["HUB_DB"], "tester", "s3cret")
check("the new login survives a restart", H2.check_login("owner", "a new secret!") and not H2.check_login("tester", "s3cret"))

s, h, b = call(HUBP, "POST", "/panelhouse/setup/away", form(kind="address", server="not a url", feed="x"), {**FORM, **NEW, **ORIGIN})
check("Away: addresses must be web addresses", s == 400 and "https://" in b, s)
s, h, b = call(HUBP, "POST", "/panelhouse/setup/away", form(kind="address", server="http://127.0.0.1:1", feed=f"http://127.0.0.1:{OTHER}"), {**FORM, **NEW, **ORIGIN})
check("Away: checked first, nothing saved when they don't reach", s == 200 and "No answer" in b and "Reaches another server" in b
      and "Save Anyway" in b and connect.settings.away_server == "", (s, connect.settings.away_server))
s, h, b = call(HUBP, "POST", "/panelhouse/setup/away", form(kind="address", server=f"http://127.0.0.1:{HUBP}/", feed=f"http://127.0.0.1:{FEEDP}"), {**FORM, **NEW, **ORIGIN})
check("Away: addresses that reach this server are saved", s == 303 and connect.settings.away_server == f"http://127.0.0.1:{HUBP}"
      and connect.settings.away_feed == f"http://127.0.0.1:{FEEDP}" and connect.settings.away_kind == "address", (s, b[:200]))
s, h, b = call(FEEDP, "GET", "/connect/addresses", headers=basic("owner", "a new secret!"))
check("phones learn them (/connect/addresses)", json.loads(b)["away"]["server"] == f"http://127.0.0.1:{HUBP}", b)
check("and new links carry them", "away=http%3A%2F%2F127.0.0.1" in connect.app_link("http://a", "http://b", "CODE", False))
s, h, b = call(HUBP, "POST", "/panelhouse/setup/away", form(kind="address", server="http://127.0.0.1:1", feed="http://127.0.0.1:1", go="force"), {**FORM, **NEW, **ORIGIN})
check("Save Anyway saves", s == 303 and connect.settings.away_server == "http://127.0.0.1:1", connect.settings.away_server)
s, h, b = call(HUBP, "POST", "/panelhouse/setup/away", form(kind="home"), {**FORM, **NEW, **ORIGIN})
check("Home Only clears them", s == 303 and connect.settings.away_server == "" and connect.settings.away_kind == "", connect.settings.away_server)

s, h, b = call(HUBP, "GET", "/panelhouse/setup/extensions", headers={**BROWSER, **NEW})
check("Extensions: none yet", s == 200 and "None yet" in b, s)
url = "https://example.com/repo/index.json"
s, h, b = call(HUBP, "POST", "/panelhouse/setup/extensions", form(go="add", url=url), {**FORM, **NEW, **ORIGIN})
check("Extensions: added in Suwayomi", s == 303 and stores == [url], (s, stores))
s, h, b = call(HUBP, "GET", "/panelhouse/setup/extensions", headers={**BROWSER, **NEW})
check("and listed", url in b, "missing")
s, h, b = call(HUBP, "POST", "/panelhouse/setup/extensions", form(go="add", url="ftp://nope"), {**FORM, **NEW, **ORIGIN})
check("Extensions: only web addresses", s == 400, s)
s, h, b = call(HUBP, "POST", "/panelhouse/setup/extensions", form(go="remove", url=url), {**FORM, **NEW, **ORIGIN})
check("Extensions: removed", s == 303 and stores == [], stores)

s, h, b = call(HUBP, "GET", "/panelhouse/setup/device", headers={**BROWSER, **NEW})
check("Your Device: a QR for your account", s == 200 and "Open in Panelhouse" in b and "Finish" in b, s)
s, h, b = call(HUBP, "POST", "/panelhouse/setup/device", form(go="save"), {**FORM, **NEW, **ORIGIN})
check("Finish: to the overview", s == 303 and h["location"] == "/panelhouse/" and H.setting("setup_done") == "1", (s, h.get("location")))
s, h, b = call(HUBP, "GET", "/panelhouse/", headers={**BROWSER, **NEW})
check("and the overview stays put now", s == 200 and 'href="/panelhouse/setup"' in b and "/panelhouse/setup/away" in b, s)
H.set_setting("setup_done", None)
s, h, b = call(HUBP, "POST", "/panelhouse/setup/done", form(), {**FORM, **NEW, **ORIGIN})
check("Set Up Later also ends it", s == 303 and H.setting("setup_done") == "1", s)

print("\n%d failed" % len(fails) if fails else "\nall passed")
sys.exit(1 if fails else 0)
