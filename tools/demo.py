"""A demo of the Panelhouse console with made-up people and a pretend Suwayomi, for screenshots and for trying
the console without a server. Nothing here talks to a real Suwayomi.

    pip install segno
    python tools/demo.py            # a server that's set up, with people
    python tools/demo.py --fresh    # a new server: the first-time setup opens after signing in
    python tools/demo.py --duplicates  # the duplicate check has found some (made-up series)
    python tools/demo.py --update   # a release with a newer one out: the Update button

Then open http://localhost:4567/panelhouse/ and sign in as demo / demo-password. Ctrl+C stops it.
"""
import argparse
import json
import os
import random
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UPSTREAM_PORT = 4599
parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument("--fresh", action="store_true", help="a new server, before its first-time setup")
parser.add_argument("--server-port", type=int, default=4567)
parser.add_argument("--feed-port", type=int, default=4580)
parser.add_argument("--name", default="Panelhouse", help="the server's name")
parser.add_argument("--duplicates", action="store_true", help="a duplicate check that found some series")
parser.add_argument("--update", action="store_true", help="release 0.2.0 with 0.3.0 out (the Update button)")
args = parser.parse_args()

os.environ.update(HUB_PORT=str(args.server_port), HUB_UPSTREAM=f"http://127.0.0.1:{UPSTREAM_PORT}",
                  HUB_DB=os.path.join(tempfile.mkdtemp(), "hub.db"), SERVER_NAME=args.name,
                  PUBLIC_SERVER_PORT=str(args.server_port), PUBLIC_FEED_PORT=str(args.feed_port))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import connect  # noqa: E402
import console  # noqa: E402
import hub  # noqa: E402

NOW = time.time()
HOUR, DAY = 3600, 86400
stores = [] if args.fresh else ["https://example.com/extensions/index.min.json"]


class PretendSuwayomi(BaseHTTPRequestHandler):
    """Answers the few GraphQL queries the console asks, with numbers that look like a lived-in server."""
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def answer(self, data, content_type="application/json"):
        body = data if isinstance(data, bytes) else json.dumps({"data": data}).encode()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.answer(b"<!doctype html><title>Suwayomi</title><p>Suwayomi's web page would be here.", "text/html")

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        request = json.loads(self.rfile.read(length) or b"{}")
        query, variables = request.get("query", ""), request.get("variables") or {}
        if "addExtensionStore" in query:
            stores.append(variables.get("url", ""))
            return self.answer({"addExtensionStore": {"clientMutationId": None}})
        if "removeExtensionStore" in query:
            if variables.get("url") in stores:
                stores.remove(variables["url"])
            return self.answer({"removeExtensionStore": {"clientMutationId": None}})
        if "extensionStores" in query:
            return self.answer({"extensionStores": {"nodes": [{"name": "Extensions", "indexUrl": u} for u in stores]}})
        if "downloaded:" in query:
            return self.answer({"downloaded": {"totalCount": 0 if args.fresh else 3184}})
        fresh = args.fresh
        return self.answer({
            "aboutServer": {"version": "v2.4.2366", "buildType": "Stable"},
            "library": {"totalCount": 0 if fresh else 248},
            "installed": {"totalCount": 0 if fresh else 6},
            "outdated": {"totalCount": 0 if fresh else 1},
            "sources": {"totalCount": 1 if fresh else 14},
            "downloadStatus": {"state": "STOPPED" if fresh else "STARTED",
                               "queue": [] if fresh else [{"state": "DOWNLOADING"}] + [{"state": "QUEUED"}] * 11},
            "lastUpdateTimestamp": {"timestamp": "0" if fresh else str(int((NOW - 2 * HOUR) * 1000))},
        })


def seed(h):
    """The owner's two devices and a couple of dozen made-up people, last seen over the past few months."""
    rng = random.Random(7)
    for device in ("iPhone", "iPad"):
        h.claim(h.new_invite("full", person=hub.OWNER), device)
    names = ["Maya Chen", "Sam Ortiz", "Priya Patel", "Jordan Lee", "Alex Kim", "Noah Brooks", "Lena Fischer",
             "Omar Haddad", "Hana Sato", "Diego Ramos", "Zoe Martin", "Kai Nakamura", "Ava Wilson", "Ivan Petrov",
             "Nia Johnson", "Leo Rossi", "Sofia Garcia", "Ethan Wright", "Amara Okafor", "Lucas Silva"]
    for i, name in enumerate(names):
        role = "full" if i in (0, 5) else "guest"
        person = None  # the first device brings the person; the others join them
        for device in rng.choice([["iPhone"], ["iPhone"], ["iPad"], ["iPhone", "iPad"], ["iPhone", "Mac"]]):
            h.claim(h.new_invite(role, person=person, name=name), device)
            person = person or h.db.execute("SELECT MAX(id) FROM people").fetchone()[0]
    # Spread out when each was added and last seen (the inactive filter is 30 days)
    for row in h.db.execute("SELECT id, person FROM devices").fetchall():
        seen = NOW - (rng.choice([60, 25 * 60]) if row[1] == hub.OWNER else
                      rng.choice([5 * 60, 40 * 60, 3 * HOUR, 20 * HOUR, 2 * DAY, 6 * DAY, 18 * DAY, 45 * DAY, 80 * DAY]))
        h.db.execute("UPDATE devices SET seen = ?, created = ? WHERE id = ?", (seen, seen - rng.randint(2, 60) * DAY, row[0]))
    for row in h.db.execute("SELECT id FROM people").fetchall():
        first = h.db.execute("SELECT MIN(created) FROM devices WHERE person = ?", (row[0],)).fetchone()[0]
        h.db.execute("UPDATE people SET created = ? WHERE id = ?", (first or NOW, row[0]))
    h.set_setting("setup_done", "1")


def seed_duplicates(folder):
    """duplicates.json as the dedupe leaves it (oldest first): made-up series and sources, in report-only mode."""
    found = [("Lanterns of the Low City", "Northwind", 212, "Paper Kite", 37),
             ("Saltwater Hymn", "Northwind", 88, "Bluefin", 88),
             ("The Ninth Orchard", "Paper Kite", 154, "Ashgrove", 12)]
    history = [{"at": NOW - (i + 1) * 5 * HOUR, "dryRun": True, "title": title,
                "kept": {"id": 100 + i, "source": kept, "chapters": kept_ch},
                "removed": {"id": 200 + i, "title": title, "source": gone, "chapters": gone_ch}}
               for i, (title, kept, kept_ch, gone, gone_ch) in enumerate(found)][::-1]
    with open(os.path.join(folder, "duplicates.json"), "w", encoding="utf-8") as f:
        json.dump(history, f)


def main():
    threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", UPSTREAM_PORT), PretendSuwayomi).serve_forever,
                     daemon=True).start()
    h = hub.Hub(os.environ["HUB_DB"], "demo", "demo-password")
    connect.settings.hub = h
    if not args.fresh:
        seed(h)
    data = tempfile.mkdtemp()
    if args.duplicates:
        seed_duplicates(data)
    release = dict(release="0.2.0", latest=lambda: "v0.3.0") if args.update else {}
    hub.serve(h, args.name, console.Console(h, data_dir=data, **release))

    class Feed(connect.ConnectRoutes, BaseHTTPRequestHandler):
        pairing = connect.Pairing(h)

        def do_GET(self):
            if not self.handle_connect_get():
                self._send(404, "text/plain", b"Not found")

        def do_POST(self):
            if not self.handle_connect_post():
                self._send(404, "text/plain", b"Not found")

        def log_message(self, *a):
            pass

    feed = ThreadingHTTPServer(("0.0.0.0", args.feed_port), Feed)
    print(f"Demo console: http://localhost:{args.server_port}/panelhouse/  (demo / demo-password)")
    try:
        feed.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
