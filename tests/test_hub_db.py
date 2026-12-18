"""Local checks for hub.db's layout upgrades (hub.migrate): fresh databases, ones from before layouts were numbered,
a newer one refused, a failed step undone. python tests/test_hub_db.py  (or pass the folder holding the server code)"""
import os, sqlite3, sys, tempfile

sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import hub

fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {detail}"))
    if not ok:
        fails.append(name)


def fresh_path():
    return os.path.join(tempfile.mkdtemp(), "hub.db")


def layout(path):
    db = sqlite3.connect(path)
    try:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        return version, tables
    finally:
        db.close()


# v0.1.0's hub.db, exactly as it made it (no layout number)
V010 = """
PRAGMA journal_mode = WAL;
CREATE TABLE IF NOT EXISTS people (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL,
    created REAL NOT NULL, removed REAL);
CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY, person INTEGER NOT NULL REFERENCES people(id), name TEXT NOT NULL,
    token TEXT UNIQUE NOT NULL, created REAL NOT NULL, seen REAL, revoked REAL);
CREATE TABLE IF NOT EXISTS invites (
    code TEXT PRIMARY KEY, person INTEGER, role TEXT NOT NULL, name TEXT,
    created REAL NOT NULL, expires REAL NOT NULL, claimed REAL);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
ALL = {"people", "devices", "invites", "settings"}

# a new server
path = fresh_path()
H = hub.Hub(path, "tester", "s3cret")
version, tables = layout(path)
check("fresh: the newest layout", version == hub.SCHEMA and ALL <= tables, (version, tables))
check("fresh: the owner is there", any(p["id"] == hub.OWNER for p in H.people()))
check("fresh: no copy for an empty database", not any(f.endswith(".bak") for f in os.listdir(os.path.dirname(path))))
H.db.close()

# a v0.1.0 server with people and a device
path = fresh_path()
db = sqlite3.connect(path)
db.executescript(V010)
db.execute("INSERT INTO people (id, name, role, created) VALUES (1, 'You', 'full', 1), (2, 'Maya', 'guest', 2)")
db.execute("INSERT INTO devices (person, name, token, created) VALUES (2, 'Maya''s iPad', ?, 3)", (hub.token_hash("maya-key"),))
db.execute("INSERT INTO settings (key, value) VALUES ('session_key', ?), ('setup_done', '1')", ("ab" * 32,))
db.commit()
db.close()
H = hub.Hub(path, "tester", "s3cret")
version, tables = layout(path)
check("v0.1.0: upgraded to the newest layout", version == hub.SCHEMA, version)
check("v0.1.0: people kept", [p["name"] for p in H.people()] == ["You", "Maya"], [p["name"] for p in H.people()])
check("v0.1.0: a device's key still works", H.who("Bearer maya-key")[0] == "guest", H.who("Bearer maya-key"))
check("v0.1.0: settings kept (no sign-out, no new setup)", H.setting("setup_done") == "1" and H.session_key == bytes.fromhex("ab" * 32))
copy = path + ".layout-0.bak"
check("v0.1.0: a copy from before the upgrade", os.path.exists(copy) and layout(copy)[0] == 0, os.listdir(os.path.dirname(path)))
if os.path.exists(copy):
    c = sqlite3.connect(copy)
    check("v0.1.0: the copy holds the data", c.execute("SELECT name FROM people WHERE id = 2").fetchone() == ("Maya",))
    c.close()
H.db.close()
H = hub.Hub(path, "tester", "s3cret")
check("an up-to-date database: nothing to do, no new copy",
      sorted(f for f in os.listdir(os.path.dirname(path)) if f.endswith(".bak")) == ["hub.db.layout-0.bak"])
H.db.close()

# the first hub (before the console): no settings table yet
path = fresh_path()
db = sqlite3.connect(path)
db.executescript(V010.replace("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);", ""))
db.execute("INSERT INTO people (id, name, role, created) VALUES (1, 'You', 'full', 1)")
db.commit()
db.close()
H = hub.Hub(path, "tester", "s3cret")
check("the first hub's database gets the settings table", "settings" in layout(path)[1] and H.setting("instance"))
H.db.close()

# a database from a newer Panelhouse
path = fresh_path()
hub.Hub(path, "tester", "s3cret").db.close()
db = sqlite3.connect(path)
db.execute(f"PRAGMA user_version = {hub.SCHEMA + 1}")
db.close()
try:
    hub.Hub(path, "tester", "s3cret")
    check("newer: refused", False, "it started")
except RuntimeError as e:
    check("newer: refused, saying what to do", "newer Panelhouse" in str(e) and ".bak" in str(e), str(e))
check("newer: left as it was", layout(path)[0] == hub.SCHEMA + 1)

# a step that fails is undone, and the layout stays where it was
path = fresh_path()
hub.Hub(path, "tester", "s3cret").db.close()


def broken(db):
    db.execute("CREATE TABLE half_done (x)")
    raise ValueError("step failed")


hub.MIGRATIONS.append(broken)
hub.SCHEMA = len(hub.MIGRATIONS)
try:
    hub.Hub(path, "tester", "s3cret")
    check("a failed step stops the start", False, "it started")
except ValueError:
    check("a failed step stops the start", True)
version, tables = layout(path)
check("a failed step is undone", version == hub.SCHEMA - 1 and "half_done" not in tables, (version, tables))
check("and a copy was made first", os.path.exists(path + f".layout-{hub.SCHEMA - 1}.bak"))
hub.MIGRATIONS.pop()
hub.SCHEMA = len(hub.MIGRATIONS)

# a copy a day, the newest seven kept
DAY = 86400
T = [1_800_000_000.0]
path = fresh_path()
H = hub.Hub(path, "tester", "s3cret", clock=lambda: T[0])
H.db.execute("INSERT INTO people (name, role, created) VALUES ('Maya', 'guest', 1)")
copy = H.backup()
c = sqlite3.connect(copy)
check("backup: a whole copy, while the database is in use",
      c.execute("SELECT name FROM people ORDER BY id").fetchall() == [("You",), ("Maya",)] and layout(copy)[0] == hub.SCHEMA)
c.close()
check("backup: named for the day, in backups/ beside hub.db",
      os.path.dirname(copy) == os.path.join(os.path.dirname(path), "backups") and os.path.basename(copy).startswith("hub-"))
if os.name == "posix":
    check("backup: only the owner can read it", oct(os.stat(copy).st_mode & 0o777) == "0o600")
    check("hub.db: only the owner can read it", oct(os.stat(path).st_mode & 0o777) == "0o600")
H.db.execute("INSERT INTO people (name, role, created) VALUES ('Noah', 'guest', 2)")
again = H.backup()
c = sqlite3.connect(copy)
check("backup: once a day (a restart doesn't overwrite it)", again == copy and
      c.execute("SELECT count(*) FROM people").fetchone()[0] == 2)
c.close()
for _ in range(9):
    T[0] += DAY
    H.backup()
kept = sorted(os.listdir(os.path.dirname(copy)))
check("backup: the newest seven kept", len(kept) == 7 and os.path.basename(copy) not in kept, kept)
check("backup: no half-made copies left", not any(f.endswith(".part") for f in kept))
H.db.close()

print("\n%d failed" % len(fails) if fails else "\nall passed")
sys.exit(1 if fails else 0)
