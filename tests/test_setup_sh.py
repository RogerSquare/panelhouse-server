"""Local checks for setup.sh: a first install, downloads from the latest release or else main, and `setup.sh update`.
A fake `docker` records what it's asked to do; a local web server stands in for GitHub. Needs `sh`.
python tests/test_setup_sh.py  (or pass the repository folder)"""
import os, shutil, subprocess, sys, tempfile, threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

REPO = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
PORT = 26080
WEB = tempfile.mkdtemp()
RELEASE = os.path.join(WEB, "releases", "latest", "download")
MAIN = os.path.join(WEB, "main")
os.makedirs(RELEASE)
os.makedirs(MAIN)


def put(folder, name, text):
    with open(os.path.join(folder, name), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


ENV_EXAMPLE = read(os.path.join(REPO, ".env.example"))
SETUP = read(os.path.join(REPO, "setup.sh"))
put(MAIN, "compose.yaml", "# main's compose\n")
put(MAIN, ".env.example", ENV_EXAMPLE)


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", PORT), partial(Quiet, directory=WEB)).serve_forever,
                 daemon=True).start()
BASE = f"http://127.0.0.1:{PORT}"

BIN = tempfile.mkdtemp()
LOG = os.path.join(tempfile.mkdtemp(), "docker.log").replace("\\", "/")
put(BIN, "docker", '#!/bin/sh\necho "$*" >> "$DOCKER_LOG"\nexit 0\n')
os.chmod(os.path.join(BIN, "docker"), 0o755)

fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {detail}"))
    if not ok:
        fails.append(name)


def install_dir():
    folder = tempfile.mkdtemp()
    shutil.copy(os.path.join(REPO, "setup.sh"), folder)
    return folder


def run(folder, *args, sources):
    if os.path.exists(LOG):
        os.remove(LOG)
    env = {**os.environ, "PATH": BIN + os.pathsep + os.environ["PATH"], "DOCKER_LOG": LOG, "PANELHOUSE_REPO": sources}
    r = subprocess.run(["sh", os.path.join(folder, "setup.sh"), *args], env=env, capture_output=True, text=True, timeout=120)
    docker = read(LOG).splitlines() if os.path.exists(LOG) else []
    return r.returncode, r.stdout + r.stderr, docker


BOTH = f"{BASE}/releases/latest/download {BASE}/main"

# before any release: main's files
folder = install_dir()
code, out, docker = run(folder, sources=BOTH)
check("first install works before any release", code == 0, out[-400:])
check("compose.yaml from main when there's no release", read(os.path.join(folder, "compose.yaml")) == "# main's compose\n")
env = read(os.path.join(folder, ".env"))
check("a login is made", "AUTH_PASSWORD=" in env and "AUTH_PASSWORD=change-me" not in env and "First login" in out, out[-300:])
check("the data folders are made", all(os.path.isdir(os.path.join(folder, "data", d)) for d in ("suwayomi", "downloads", "feed", "hub")))
check("then it starts", "compose up -d" in docker, docker)
if os.name == "posix":
    check(".env is private", oct(os.stat(os.path.join(folder, ".env")).st_mode & 0o777) == "0o600")

# a release: its files come first (.env.example is env.example there)
put(RELEASE, "compose.yaml", "# release 1\n")
put(RELEASE, "env.example", ENV_EXAMPLE + "# from the release\n")
put(RELEASE, "setup.sh", SETUP + "# release 1's setup.sh\n")
folder = install_dir()
code, out, docker = run(folder, sources=BOTH)
check("first install from the release", code == 0 and read(os.path.join(folder, "compose.yaml")) == "# release 1\n", out[-300:])
check(".env.example from the release's env.example", read(os.path.join(folder, ".env.example")).endswith("# from the release\n"))
env_before = read(os.path.join(folder, ".env"))

code, out, docker = run(folder, "update", sources=BOTH)
check("update with nothing new: no .bak", code == 0 and not os.path.exists(os.path.join(folder, "compose.yaml.bak")), out[-300:])
check("update pulls, then restarts", docker[-2:] == ["compose pull", "compose up -d"], docker)

put(RELEASE, "compose.yaml", "# release 2\n")
code, out, docker = run(folder, "update", sources=BOTH)
check("update brings the new compose.yaml", code == 0 and read(os.path.join(folder, "compose.yaml")) == "# release 2\n", out[-300:])
check("and keeps the old one", read(os.path.join(folder, "compose.yaml.bak")) == "# release 1\n" and "compose.yaml.bak" in out)
check("update keeps .env", read(os.path.join(folder, ".env")) == env_before)
check("update replaces setup.sh with the release's", read(os.path.join(folder, "setup.sh")).endswith("# release 1's setup.sh\n"))
check("no partial files left", not [f for f in os.listdir(folder) if f.endswith(".part")], os.listdir(folder))

folder = install_dir()
code, out, docker = run(folder, "update", sources=BOTH)
check("update without an install says so, changes nothing", code != 0 and "no .env" in out
      and docker == ["compose version"] and not os.path.exists(os.path.join(folder, "compose.yaml")), (code, out[-200:], docker))

folder = install_dir()
code, out, docker = run(folder, sources=f"{BASE}/nowhere")
check("nothing to download: stops, says so, starts nothing", code != 0 and "Couldn't download compose.yaml" in out
      and "compose up -d" not in docker and not os.path.exists(os.path.join(folder, "compose.yaml")), (code, out[-300:]))

print("\n%d failed" % len(fails) if fails else "\nall passed")
sys.exit(1 if fails else 0)
