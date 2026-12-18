"""Local checks for the feed port: it serves feed.json and the covers, and nothing else from its data folder.
python tests/test_feed.py  (or pass the folder holding the server code)"""
import http.client, json, os, sys, tempfile, threading, types
from functools import partial
from http.server import ThreadingHTTPServer

DATA = tempfile.mkdtemp()
PORT = 24680
os.environ.update(AUTH_USERNAME="tester", AUTH_PASSWORD="s3cret", DATA_DIR=DATA, SERVER_NAME="Test Shelf",
                  HUB_DB=os.path.join(tempfile.mkdtemp(), "h.db"))
# The checks need neither Pillow nor segno
pil = types.ModuleType("PIL")
pil.Image = types.SimpleNamespace(LANCZOS=1)
sys.modules["PIL"] = pil
seg = types.ModuleType("segno")
seg.make = lambda *a, **k: None
sys.modules["segno"] = seg
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import hub, connect, feed
from dedupe import title_key

FILES = {
    "feed.json": b'{"version": 1, "rows": []}',
    "img/c/42.jpg": b"\xff\xd8 a cover",
    # private: the library, the duplicate check's history and the old report, caches, anything else left here
    "library-titles.json": b'["My Secret Series"]',
    "duplicates.json": b"[]",
    "duplicates.html": b"<p>old report</p>",
    "anilist_ids.json": b"{}",
    "hub.db": b"SQLite format 3",
    "img/c/notes.txt": b"not a cover",
}
for name, body in FILES.items():
    os.makedirs(os.path.dirname(os.path.join(DATA, name)), exist_ok=True)
    with open(os.path.join(DATA, name), "wb") as f:
        f.write(body)

H = hub.Hub(os.environ["HUB_DB"], "tester", "s3cret")
connect.settings.hub = H
feed.FeedHandler.pairing = connect.Pairing(H)
threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", PORT), partial(feed.FeedHandler, directory=DATA)).serve_forever,
                 daemon=True).start()


def call(method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
    c.request(method, path, body=body, headers=headers or {})
    r = c.getresponse()
    b = r.read()
    c.close()
    return r.status, {k.lower(): v for k, v in r.getheaders()}, b


fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {detail}"))
    if not ok:
        fails.append(name)


s, h, b = call("GET", "/feed.json")
check("feed.json is served", s == 200 and b == FILES["feed.json"] and h.get("cache-control") == "no-cache", (s, b[:60]))
s, h, b = call("GET", "/feed.json?since=1")
check("feed.json with a query", s == 200, s)
s, h, b = call("GET", "/img/c/42.jpg")
check("a cover is served", s == 200 and b == FILES["img/c/42.jpg"] and "max-age" in h.get("cache-control", ""), (s, h))
s, h, b = call("HEAD", "/img/c/42.jpg")
check("HEAD on a cover", s == 200, s)

for path in ["/", "/img/", "/img/c/", "/img", "/img/c"]:
    s, h, b = call("GET", path)
    check(f"no folder list at {path}", s == 404 and b"library-titles" not in b and b"42.jpg" not in b, (s, b[:80]))
for name in FILES:
    if name in ("feed.json", "img/c/42.jpg"):
        continue
    s, h, b = call("GET", "/" + name)
    check(f"{name} is private", s == 404 and FILES[name] not in b, s)
s, h, b = call("HEAD", "/library-titles.json")
check("HEAD can't see private files either", s == 404, s)
for path in ["/img/c/../../library-titles.json", "/img/c/%2e%2e/%2e%2e/library-titles.json", "/img/c/42.jpg/../../hub.db",
             "/feed.json/../library-titles.json", "//library-titles.json", "/img/c/42.jpg%00.txt"]:
    s, h, b = call("GET", path)
    check(f"no way round it: {path}", s == 404 and b"Secret" not in b and b"SQLite" not in b, (s, b[:60]))

s, h, b = call("GET", "/connect/ping")
check("the connect routes still answer", s == 200 and "panelhouse" in json.loads(b), (s, b))
s, h, b = call("POST", "/connect/claim", json.dumps({"code": "WRONG123", "device": "Phone"}).encode(),
               {"Content-Type": "application/json"})
check("a claim still reaches the hub", s in (400, 404, 410) and b"error" in b, (s, b))

feed.EXCLUDE_TITLES_URL = os.path.join(DATA, "library-titles.json")
check("a second server reads the library list from a file", feed.excluded_titles() == {title_key("My Secret Series")},
      feed.excluded_titles())
feed.EXCLUDE_TITLES_URL = os.path.join(DATA, "missing.json")
try:
    feed.excluded_titles()
    check("a missing list stops the build (never a feed that shows the other library)", False, "no error")
except RuntimeError:
    check("a missing list stops the build (never a feed that shows the other library)", True)

print("\n%d failed" % len(fails) if fails else "\nall passed")
sys.exit(1 if fails else 0)
