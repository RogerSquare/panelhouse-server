"""The server's web console, on the server address (the hub's port) under /panelhouse/ (see hub.py).

Sign in once on a form with the server's login. The session is a cookie that the hub honours everywhere on this
address, so Suwayomi's own web page (at /) opens without signing in again, and a browser that opens Suwayomi's
page without a session is sent here first.

  GET  /panelhouse/login, POST /panelhouse/login     sign in (wrong logins are limited per address: hub.py)
  GET  /panelhouse/logout                            sign out
  GET  /panelhouse/                                  overview: Suwayomi's state, shortcuts into it, people and devices
  GET  /panelhouse/connect                           a QR code that adds a device of yours (?guest=1: a guest)
  GET  /panelhouse/status?code=                      {"state": ...} for the QR page
  GET  /panelhouse/duplicates                        the duplicate check's report (the same series from two sources)
  POST /panelhouse/action                            rename, revoke, remove, invite, add a device
  GET  /panelhouse/setup/<step>, POST                the first-time setup (walkthrough.py)
  GET  /panelhouse/ping                              {"panelhouse": id}: the setup's check that an address is this server

Apps and scripts can use the admin login (Basic) here too; the console never asks a browser for it with a pop-up.
"""
import base64
import hmac
import html
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request

import segno

import connect
from hub import (CONSOLE, HUB_UPSTREAM, LOCKED, LOGIN_WINDOW, OWNER, SESSION_COOKIE, SESSION_DAYS, address_of,
                 same_origin, signed_in)

# People not seen for this long show under Inactive (to clear out in bulk)
IDLE_DAYS = 30

STATE_QUERY = """{
  aboutServer { version buildType }
  library: mangas(condition: {inLibrary: true}) { totalCount }
  installed: extensions(condition: {isInstalled: true}) { totalCount }
  outdated: extensions(condition: {isInstalled: true, hasUpdate: true}) { totalCount }
  sources { totalCount }
  downloadStatus { state queue { state } }
  lastUpdateTimestamp { timestamp }
}"""
# This build's release ("0.2.0"; "dev" or a branch name for builds that aren't releases), set by the image
RELEASE = os.environ.get("PANELHOUSE_RELEASE", "dev")
# Once a day the console asks GitHub for the newest release, to show an Update button. "false" turns that off.
UPDATE_CHECK = os.environ.get("UPDATE_CHECK", "true").lower() != "false"
RELEASES = "https://github.com/RogerSquare/panelhouse-server/releases"
LATEST_API = "https://api.github.com/repos/RogerSquare/panelhouse-server/releases/latest"


def version_tuple(text):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", (text or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def latest_release(timeout=10):
    """The newest release's tag on GitHub, or None when it can't be told. Sends nothing about this server."""
    request = urllib.request.Request(LATEST_API, headers={"Accept": "application/vnd.github+json",
                                                          "User-Agent": f"panelhouse-server/{RELEASE}"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as r:
            return json.load(r).get("tag_name")
    except (OSError, ValueError):
        return None


def update_available(current, newest):
    have, latest = version_tuple(current), version_tuple(newest)
    return bool(have and latest and latest > have)


# Seconds on a big library (10,000 chapters: ~9 s), so it's counted in the background and kept a while
SAVED_QUERY = "{ downloaded: chapters(condition: {isDownloaded: true}) { totalCount } }"
SAVED_MINUTES = 10

def suwayomi_state(hub, timeout=5, query=STATE_QUERY):
    """What Suwayomi reports about itself, or None when it doesn't answer."""
    login = base64.b64encode(f"{hub.admin_user}:{hub.admin_password}".encode()).decode()
    request = urllib.request.Request(HUB_UPSTREAM + "/api/graphql", data=json.dumps({"query": query}).encode(),
                                     headers={"Content-Type": "application/json", "Authorization": "Basic " + login})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response).get("data") or None
    except (OSError, ValueError):
        return None


# Glyphs: line icons in the manner of SF Symbols, drawn for this page (24 x 24, stroked in the text colour)
GLYPHS = {
    "server": '<rect x="3.5" y="4" width="17" height="7" rx="2"/><rect x="3.5" y="13" width="17" height="7" rx="2"/>'
              '<circle cx="7.5" cy="7.5" r="1.1" fill="currentColor" stroke="none"/>'
              '<circle cx="7.5" cy="16.5" r="1.1" fill="currentColor" stroke="none"/>',
    "books": '<rect x="2.5" y="4" width="4.5" height="16" rx="1"/><rect x="8.5" y="4" width="4.5" height="16" rx="1"/>'
             '<path d="M14.8 5.4l3.9-1 3 15.1-3.9 1z"/><path d="M2.5 8h4.5M8.5 8h4.5"/>',
    "bell": '<path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 1.5h-15z"/><path d="M10 20.5a2.2 2.2 0 0 0 4 0"/>',
    "globe": '<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17"/>'
             '<path d="M12 3.5c2.5 2.4 3.7 5.2 3.7 8.5s-1.2 6.1-3.7 8.5c-2.5-2.4-3.7-5.2-3.7-8.5s1.2-6.1 3.7-8.5z"/>',
    "puzzle": '<path d="M4.5 7.5h3.5a2.6 2.6 0 1 1 5 0h3.5v3.5a2.6 2.6 0 1 1 0 5v3.5h-12z"/>',
    "download": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5v8.5M8.5 12.5 12 16l3.5-3.5"/>',
    "box": '<path d="M12 3.5 20 7.5v9l-8 4-8-4v-9z"/><path d="M4 7.5l8 4 8-4M12 11.5v9"/>',
    "backup": '<path d="M4.5 12a7.5 7.5 0 1 0 2.2-5.3L4.5 8.9"/><path d="M4.5 4.5v4.4h4.4"/><path d="M12 8v4.3l2.8 1.7"/>',
    "gear": '<circle cx="12" cy="12" r="5.6"/><circle cx="12" cy="12" r="2.2"/>'
            '<circle cx="12" cy="12" r="7.6" stroke-width="2.6" stroke-dasharray="2.6 3.37" stroke-linecap="butt"/>',
    "open": '<path d="M13.5 4.5h6v6M19.5 4.5l-8 8"/><path d="M17.5 13.5v4a2 2 0 0 1-2 2h-9a2 2 0 0 1-2-2v-9a2 2 0 0 1 2-2h4"/>',
    "signout": '<path d="M13.5 4.5h-6a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2h6"/><path d="M10.5 12h10M17 8.5l3.5 3.5-3.5 3.5"/>',
    "iphone": '<rect x="7" y="3" width="10" height="18" rx="2.6"/><path d="M10.6 5.6h2.8"/>',
    "ipad": '<rect x="4.5" y="3.5" width="15" height="17" rx="2.2"/><path d="M11 17.6h2"/>',
    "laptop": '<rect x="5" y="5.5" width="14" height="10" rx="1.6"/><path d="M3 18.5h18"/>',
    "qr": '<rect x="4" y="4" width="6" height="6" rx="1.2"/><rect x="14" y="4" width="6" height="6" rx="1.2"/>'
          '<rect x="4" y="14" width="6" height="6" rx="1.2"/><path d="M14 14h2.5v2.5H14zM17.5 17.5H20V20h-2.5z"/>',
    "invite": '<circle cx="10" cy="8" r="3.6"/><path d="M3.5 19.5c.8-3.4 3.3-5.5 6.5-5.5 1.3 0 2.5.3 3.5.9"/>'
              '<path d="M18.5 13.5v6M15.5 16.5h6"/>',
    "person": '<circle cx="12" cy="8" r="3.8"/><path d="M4.5 20c.9-3.8 3.8-6 7.5-6s6.6 2.2 7.5 6"/>',
    "pencil": '<path d="M15.5 4.5l4 4L9 19H5v-4z"/><path d="M13 7l4 4"/>',
    "minus": '<circle cx="12" cy="12" r="8.5"/><path d="M8 12h8"/>',
    "trash": '<path d="M4.5 6.5h15M9.5 6.5v-2h5v2"/><path d="M6.5 6.5l1 13h9l1-13"/><path d="M10 10v6M14 10v6"/>',
    "house": '<path d="M4 11l8-7 8 7"/><path d="M6 9.5V20h12V9.5"/><path d="M10 20v-5h4v5"/>',
    "copy": '<rect x="8.5" y="8.5" width="11" height="12" rx="2"/>'
            '<path d="M15.5 5.5V5A1.5 1.5 0 0 0 14 3.5H6A1.5 1.5 0 0 0 4.5 5v9.5A1.5 1.5 0 0 0 6 16h.5"/>',
    "check": '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    "back": '<path d="M14.5 5 8 12l6.5 7"/>',
    "close": '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
    "key": '<circle cx="8" cy="12" r="3.5"/><path d="M11.5 12h9M17.5 12v3M20.5 12v2"/>',
    "chevron": '<path d="M9.5 5l6.5 7-6.5 7"/>',
    "select": '<circle cx="12" cy="12" r="8.5"/><path d="M8.2 12.3l2.6 2.6 5-5.4"/>',
    "search": '<circle cx="10.5" cy="10.5" r="6"/><path d="M15 15l5 5"/>',
    "sort": '<path d="M8 19V5M4.5 8.5 8 5l3.5 3.5M16 5v14M12.5 15.5 16 19l3.5-3.5"/>',
    "sliders": '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
}

# Suwayomi's own pages, beside the numbers
TOOLS = [
    ("Sources", "globe", "/browse?tab=sources"),
    ("Repositories", "box", "/settings/browse/extension-stores"),
    ("Backups", "backup", "/settings/backup"),
    ("Settings", "gear", "/settings"),
]

esc = html.escape


def glyph(name, cls=""):
    return f'<svg class="g {cls}" viewBox="0 0 24 24" aria-hidden="true">{GLYPHS[name]}</svg>'


def t(text):
    """Text inside a link. An inline block: a browser set to underline every link (Zen, Firefox's "always
    underline links") underlines the link, and the underline doesn't reach into an inline block."""
    # Two spans: inside a flex box the outer one becomes a block, the inner one stays an inline block
    return f'<span><span class="t">{esc(text)}</span></span>'


def device_glyph(name):
    name = name.lower()
    return "ipad" if "ipad" in name else "laptop" if "mac" in name else "iphone"


def initials(name):
    """Two words, or a name in two capitalised parts (MayaChen): both first letters; else the first letter."""
    words = [w for w in name.split() if w[:1].isalnum()]
    if len(words) == 1:
        words = re.findall(r"[A-Z][a-z]+", words[0]) if len(re.findall(r"[A-Z][a-z]+", words[0])) > 1 else words
    return "".join(w[0] for w in words[:2]).upper() or "?"


def ago(t, now, short=False):
    if not t:
        return "never"
    minutes = int((now - t) / 60)
    if minutes < 2:
        return "now" if short else "just now"
    if minutes < 60:
        return f"{minutes} min" if short else f"{minutes} min ago"
    hours = minutes // 60
    if hours < 48:
        return f"{hours} h" if short else f"{hours} h ago"
    return time.strftime("%b %d", time.localtime(t)).replace(" 0", " ")


def safe_next(value):
    """Only somewhere on this address."""
    if value and value.startswith("/") and not value.startswith(("//", "/\\")):
        return value
    return CONSOLE + "/"


STYLE = """
  :root { color-scheme: light dark; --bg: #f2f2f7; --card: #fff; --fill: rgba(120,120,128,.12);
          --line: rgba(60,60,67,.16); --text: #000; --dim: #6e6e73; --blue: #007aff; --green: #34c759;
          --orange: #ff9500; --red: #ff3b30;
          font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI Variable Text", "Segoe UI",
                       system-ui, sans-serif; }
  @media (prefers-color-scheme: dark) {
    :root { --bg: #000; --card: #1c1c1e; --fill: rgba(120,120,128,.24); --line: rgba(84,84,88,.5); --text: #fff;
            --dim: #8e8e93; --blue: #0a84ff; --green: #30d158; --orange: #ff9f0a; --red: #ff453a; } }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--text); -webkit-text-size-adjust: 100%;
         -webkit-font-smoothing: antialiased; }
  a { color: inherit; text-decoration: none; }
  .t { display: inline-block; }
  [hidden] { display: none !important; }
  .g { width: 22px; height: 22px; flex: none; fill: none; stroke: currentColor; stroke-width: 1.8;
       stroke-linecap: round; stroke-linejoin: round; display: block; }
  main { width: min(100%, 820px); margin: 0 auto; padding: 28px 20px 56px; }
  form { margin: 0; }
  button { font: inherit; color: inherit; }
  .card { background: var(--card); border-radius: 16px; }
  .iconbtn { width: 36px; height: 36px; border-radius: 50%; border: 0; padding: 0; display: inline-grid;
             place-items: center; background: var(--fill); color: var(--blue); cursor: pointer; flex: none; }
  .iconbtn .g { width: 19px; height: 19px; }
  .iconbtn.small { width: 30px; height: 30px; }
  .iconbtn.small .g { width: 17px; height: 17px; }
  .iconbtn.danger { color: var(--red); }
  .iconbtn:hover, .pill:hover, .tile:hover, .tool:hover { filter: brightness(1.15); }
  .pill { height: 36px; padding: 0 14px 0 11px; border: 0; border-radius: 18px; display: inline-flex;
          align-items: center; gap: 6px; background: var(--fill); color: var(--blue); font-size: 15px;
          font-weight: 600; cursor: pointer; white-space: nowrap; }
  .pill .g { width: 18px; height: 18px; }
  .pill.primary { background: var(--blue); color: #fff; }
  input[type=text], input[type=password], input[type=search] { font: inherit; font-size: 16px; color: inherit;
      background: none; border: 0; outline: 0; min-width: 0; width: 100%; padding: 0; -webkit-appearance: none;
      appearance: none; }
"""


def favicon():
    """The tab icon: the server glyph, white on a blue tile, as a data URL."""
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="7" fill="#0a84ff"/>'
           '<g transform="translate(4 4)" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round" '
           'stroke-linejoin="round">' + GLYPHS["server"].replace("currentColor", "#fff") + '</g></svg>')
    return "data:image/svg+xml," + urllib.parse.quote(svg)


def shell(title, body, extra_style="", script=""):
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="robots" content="noindex">
<link rel="icon" type="image/svg+xml" href="{favicon()}">
<title>{esc(title)}</title>
<style>{STYLE}{extra_style}</style></head>
<body>{body}{script}</body></html>"""


def login_page(next_path, error=None, username=""):
    name = connect.settings.name
    message = f'<p class="error" role="alert">{esc(error)}</p>' if error else ""
    body = f"""<main class="login">
  <span class="appicon">{glyph("server")}</span>
  <h1>{esc(name)}</h1>
  <form method="post" action="{CONSOLE}/login">
    <input type="hidden" name="next" value="{esc(next_path)}">
    <div class="card fields">
      <label class="field" title="Username">{glyph("person")}<input type="text" name="username" value="{esc(username)}"
        placeholder="Username" aria-label="Username" autocomplete="username" autocapitalize="none" autocorrect="off"
        spellcheck="false" required {"" if username else "autofocus"}></label>
      <label class="field" title="Password">{glyph("key")}<input type="password" name="password" placeholder="Password"
        aria-label="Password" autocomplete="current-password" required {"autofocus" if username else ""}></label>
    </div>
    {message}
    <button class="pill primary wide" type="submit">Sign In</button>
  </form>
</main>"""
    style = """
  main.login { width: min(100%, 380px); min-height: 100vh; display: flex; flex-direction: column;
               justify-content: center; align-items: center; text-align: center; }
  .appicon { width: 68px; height: 68px; border-radius: 16px; background: var(--card); display: grid;
             place-items: center; color: var(--text); }
  .appicon .g { width: 36px; height: 36px; stroke-width: 1.6; }
  .login h1 { font-size: 28px; font-weight: 700; margin: 14px 0 24px; }
  .login form { width: 100%; }
  .fields { overflow: hidden; text-align: left; }
  .field { display: flex; align-items: center; gap: 12px; padding: 0 16px; height: 50px; }
  .field + .field { border-top: .5px solid var(--line); }
  .field .g { color: var(--dim); width: 20px; height: 20px; }
  .wide { width: 100%; justify-content: center; height: 50px; border-radius: 14px; font-size: 17px; margin-top: 16px;
          padding: 0; }
  .error { color: var(--red); font-size: 14px; margin: 12px 0 0; }
"""
    return shell(f"Sign In · {name}", body, style)


def overview_page(state, people, csrf, now, addresses, saved=None, duplicates=0, release=(RELEASE, None)):
    name = connect.settings.name

    def stat(label, icon, value, href, badge=None, badge_tip="", badge_class=""):
        flag = f'<span class="badge {badge_class}" title="{esc(badge_tip)}">{t(badge)}</span>' if badge else ""
        return f"""<a class="tile card" href="{esc(href)}" title="Open {esc(label)} in Suwayomi">{glyph(icon)}{flag}
      <span class="value">{t(value)}</span><span class="label">{t(label)}</span></a>"""

    if state:
        about = state.get("aboutServer") or {}
        status = f'<span class="dot ok"></span>Running · {esc(about.get("version", ""))}'
        count = lambda key: (state.get(key) or {}).get("totalCount", 0)
        downloads = state.get("downloadStatus") or {}
        queued = len(downloads.get("queue") or [])
        running = downloads.get("state") == "STARTED"
        try:
            checked = int((state.get("lastUpdateTimestamp") or {}).get("timestamp") or 0) / 1000
        except ValueError:
            checked = 0
        outdated = count("outdated")
        stats = "".join([
            stat("Library", "books", f"{count('library'):,}", "/library"),
            stat("Updates", "bell", ago(checked, now) if checked else "Not yet", "/updates"),
            stat("Extensions", "puzzle", f"{count('installed'):,}", "/browse?tab=extensions",
                 f"{outdated:,}" if outdated else None, f"{outdated} with updates"),
            stat("Downloads", "download", f"{saved:,}" if saved is not None else "—", "/downloads",
                 f"{queued:,}" if queued else None, f"{queued} queued" + ("" if running else ", paused"),
                 "blue" if running else "gray"),
        ])
    else:
        status = '<span class="dot bad"></span>Not answering'
        stats = "".join(stat(label, icon, "—", href) for label, icon, href in [
            ("Library", "books", "/library"), ("Updates", "bell", "/updates"),
            ("Extensions", "puzzle", "/browse?tab=extensions"), ("Downloads", "download", "/downloads")])
    tools = "".join(f'<a class="tool card" href="{esc(href)}" title="Open {esc(label)} in Suwayomi">'
                    f'{glyph(icon)}<span class="label">{t(label)}</span></a>' for label, icon, href in TOOLS)

    def hidden(action):
        return f'<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="{action}">'

    # People: one line each, opened for their devices and actions. Built for hundreds: search, filters, sorting,
    # select-many; every button posts through one shared form (#act) so each row stays small.
    idle_after = now - IDLE_DAYS * 86400
    full = sum(1 for p in people if p["role"] == "full")
    idle = sum(1 for p in people if p["id"] != OWNER and (p.get("seen") or 0) < idle_after)

    def device_row(d):
        return f"""<li>{glyph(device_glyph(d['name']))}<span class="dname">{esc(d['name'])}</span>
          <span class="seen" title="Added {ago(d['created'], now)}">{ago(d['seen'], now, short=True)}</span>
          <button form="act" name="do" value="revoke:{d['id']}" class="iconbtn small danger"
            data-confirm="Revoke {esc(d['name'])}? It loses this server and its downloads."
            title="Revoke {esc(d['name'])}" aria-label="Revoke {esc(d['name'])}">{glyph("minus")}</button></li>"""

    def row(p):
        owner = p["id"] == OWNER
        seen = p.get("seen") or 0
        devices = p["devices"]
        role = "Full Access" if p["role"] == "full" else "Guest"
        search = " ".join([p["name"]] + [d["name"] for d in devices]).lower()
        pick = '<span class="pick"></span>' if owner else \
            f'<label class="pick"><input type="checkbox" name="person" value="{p["id"]}" form="bulk" ' \
            f'aria-label="Select {esc(p["name"])}"></label>'
        add = f'<a class="pill small" href="{CONSOLE}/connect">{glyph("qr")}{t("Add Device")}</a>' if owner else \
            f'<button form="act" name="do" value="device:{p["id"]}" class="pill small">{glyph("qr")}<span>Add Device</span></button>'
        remove = "" if owner else \
            f'<button form="act" name="do" value="remove:{p["id"]}" class="pill small danger" ' \
            f'data-confirm="Remove {esc(p["name"])}? Their devices lose this server and its downloads.">' \
            f'{glyph("trash")}<span>Remove</span></button>'
        meta = f'{glyph("iphone")}<span>{len(devices)}</span><span class="dim">{ago(seen, now, short=True)}</span>' \
            if devices else '<span class="dim none">No devices</span>'
        return f"""<div class="prow" data-person="{p['id']}" data-role="{p['role']}" data-search="{esc(search)}"
      data-name="{esc(p['name'].lower())}" data-seen="{int(seen)}" data-created="{int(p['created'])}"
      data-idle="{1 if not owner and seen < idle_after else 0}"{' data-owner="1"' if owner else ''}>{pick}
      <details><summary>
        <span class="avatar">{esc(initials(p['name']))}</span>
        <span class="pname"><span class="name">{esc(p['name'])}</span><span class="chip {p['role']}">{role}</span></span>
        <span class="pmeta">{meta}</span>{glyph("chevron", "chev")}
      </summary>
      <div class="pbody">
        <ul>{"".join(device_row(d) for d in devices) or '<li class="none">No devices</li>'}</ul>
        <div class="pacts">{add}<button type="button" class="pill small" data-rename="{p['id']}"
          data-name="{esc(p['name'])}">{glyph("pencil")}<span>Rename</span></button>{remove}</div>
      </div></details></div>"""

    chip = lambda key, label, n, tip="": \
        f'<button type="button" class="fchip{" on" if key == "all" else ""}" data-filter="{key}" title="{tip}">' \
        f'{label}<span>{n:,}</span></button>'
    filters = "".join([chip("all", "All", len(people)), chip("full", "Full Access", full),
                       chip("guest", "Guests", len(people) - full),
                       chip("idle", "Inactive", idle, f"Not seen in {IDLE_DAYS} days")])

    home_server, home_feed, away_server, away_feed = addresses
    rows = [("house", "Home", home_server), ("house", "Home Feed", home_feed)]
    rows += [("globe", "Away", away_server), ("globe", "Away Feed", away_feed or away_server)] if away_server \
        else [("globe", "Away", "")]
    address_html = "".join(
        f"""<div class="arow">{glyph(icon)}<span class="alabel">{esc(label)}</span>
        <span class="avalue{'' if value else ' unset'}" title="{esc(value)}">{esc(value) or "Not set"}</span>"""
        + (f"""<button type="button" class="iconbtn small" data-copy="{esc(value)}" title="Copy" aria-label="Copy {esc(label)}">
        {glyph("copy", "c1")}{glyph("check", "c2")}</button>""" if value else "") + "</div>"
        for icon, label, value in rows)

    body = f"""<main id="main">
  <header class="top">
    <span class="appicon">{glyph("server")}</span>
    <div class="id"><h1>{esc(name)}</h1><p class="status">{status}</p></div>
    {update_button(*release)}
    <a class="iconbtn" href="{CONSOLE}/setup" title="Setup" aria-label="Setup">{glyph("sliders")}</a>
    <a class="iconbtn" href="{CONSOLE}/logout" title="Sign Out" aria-label="Sign Out">{glyph("signout")}</a>
  </header>

  <div class="head"><h2>Suwayomi</h2>
    <a class="pill primary" href="/" id="open-suwayomi" title="Open Suwayomi">{glyph("open")}{t("Open")}</a></div>
  <div class="grid">{stats}</div>
  <div class="grid tools">{tools}</div>
  {duplicates_row(duplicates)}

  <div class="head"><h2>People <span class="count">{len(people):,}</span></h2>
    <div class="headacts">
      <button type="button" class="pill" data-select title="Select people">{glyph("select")}<span>Select</span></button>
      <button type="button" class="pill" data-open="invite" title="Invite someone">{glyph("invite")}<span>Invite</span></button>
    </div></div>
  <div class="filterbar">
    <label class="search">{glyph("search")}<input type="search" id="q" placeholder="Search people and devices"
      aria-label="Search people and devices" autocomplete="off"></label>
    <div class="fchips">{filters}</div>
    <label class="sort" title="Sort">{glyph("sort")}<select id="sort" aria-label="Sort">
      <option value="name">Name</option><option value="seen">Last Seen</option><option value="new">Newest</option>
    </select></label>
  </div>
  <div class="card plist"><div class="rows" id="people">{"".join(row(p) for p in people)}</div>
    <p class="empty" id="empty" hidden>No one matches.</p></div>
  <button type="button" class="pill more" id="more" hidden>{glyph("chevron", "down")}<span>Show More</span></button>

  <div class="head"><h2>Addresses</h2>
    <a class="pill" href="{CONSOLE}/setup/away" title="Change how phones reach the server">{glyph("globe")}{t("Change")}</a></div>
  <div class="card addresses">{address_html}</div>
  {version_line(release[0])}
</main>

<form id="act" method="post" action="{CONSOLE}/action"><input type="hidden" name="csrf" value="{csrf}"></form>
<form id="bulk" method="post" action="{CONSOLE}/action">{hidden("remove_many")}</form>
<div class="bulkbar card" role="toolbar" aria-label="Selected people">
  <span id="picked">0 Selected</span>
  <button type="button" class="pill small" data-pick-all>{glyph("select")}<span>All Shown</span></button>
  <button form="bulk" class="pill small danger" id="bulk-remove" disabled>{glyph("trash")}<span>Remove</span></button>
  <button type="button" class="iconbtn small" data-select title="Done" aria-label="Done">{glyph("close")}</button>
</div>

<dialog id="invite" class="card">
  <form method="post" action="{CONSOLE}/action">
    {hidden("invite")}
    <div class="sheethead"><h3>Invite</h3>
      <button type="button" class="iconbtn small" data-close title="Close" aria-label="Close">{glyph("close")}</button></div>
    <label class="field card">{glyph("person")}<input type="text" name="name" placeholder="Their name" maxlength="60"
      autocomplete="off" aria-label="Their name" required></label>
    <div class="seg">
      <label title="Their own library and progress. Can't change the server."><input type="radio" name="role" value="guest" checked>
        <span>{glyph("person")}Guest</span></label>
      <label title="Can change extensions and settings."><input type="radio" name="role" value="full">
        <span>{glyph("key")}Full Access</span></label>
    </div>
    <button class="pill primary wide">{glyph("qr")}<span>Make Invite</span></button>
  </form>
</dialog>

<dialog id="rename" class="card">
  <form method="post" action="{CONSOLE}/action">
    {hidden("rename")}<input type="hidden" name="person" value="">
    <div class="sheethead"><h3>Rename</h3>
      <button type="button" class="iconbtn small" data-close title="Close" aria-label="Close">{glyph("close")}</button></div>
    <label class="field card">{glyph("person")}<input type="text" name="name" maxlength="60" autocomplete="off"
      aria-label="Name" required></label>
    <button class="pill primary wide">{glyph("check")}<span>Save</span></button>
  </form>
</dialog>"""
    style = """
  .top { display: flex; align-items: center; gap: 10px; margin: 0 2px 8px; }
  .top .appicon { margin-right: 4px; }
  .appicon { width: 52px; height: 52px; border-radius: 13px; background: var(--card); display: grid;
             place-items: center; flex: none; }
  .appicon .g { width: 28px; height: 28px; stroke-width: 1.6; }
  .id { flex: 1; min-width: 0; }
  h1 { font-size: 28px; font-weight: 700; margin: 0; letter-spacing: -.01em; }
  .status { margin: 2px 0 0; color: var(--dim); font-size: 14px; }
  .dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 6px; vertical-align: 1px; }
  .dot.ok { background: var(--green); } .dot.bad { background: var(--red); }
  .head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin: 28px 2px 12px;
          min-height: 36px; }
  .headacts { display: flex; gap: 8px; }
  h2 { font-size: 22px; font-weight: 700; margin: 0; }
  h2 .count { font-size: 15px; font-weight: 600; color: var(--dim); margin-left: 4px; }
  .grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }
  .grid + .grid { margin-top: 12px; }
  .tile { position: relative; padding: 14px; display: flex; flex-direction: column; min-width: 0; }
  .tile > .g { width: 26px; height: 26px; margin-bottom: 14px; }
  .tile .value { font-size: 24px; font-weight: 700; line-height: 1.15; white-space: nowrap; overflow: hidden;
                 text-overflow: ellipsis; }
  .tile .label { font-size: 14px; color: var(--dim); margin-top: 2px; }
  .badge { position: absolute; top: 12px; right: 12px; min-width: 24px; height: 24px; padding: 0 7px;
           border-radius: 12px; background: var(--red); color: #fff; font-size: 13px; font-weight: 600;
           display: grid; place-items: center; }
  .badge.blue { background: var(--blue); } .badge.gray { background: #636366; }
  .tool { padding: 16px 8px 13px; display: flex; flex-direction: column; align-items: center; gap: 9px;
          font-size: 13px; color: var(--dim); }
  .tool .g { width: 28px; height: 28px; color: var(--text); }
  .iconbtn.update { position: relative; }
  .iconbtn.update::after { content: ""; position: absolute; top: 3px; right: 3px; width: 8px; height: 8px;
                           border-radius: 50%; background: var(--red); }
  .version { text-align: center; color: var(--dim); font-size: 13px; margin: 28px 0 0; }
  .version a { color: inherit; }
  .navrow { display: flex; align-items: center; gap: 12px; height: 50px; padding: 0 14px 0 16px; margin-top: 12px;
            font-size: 17px; }
  .navrow .n { margin-left: auto; color: var(--dim); }
  .navrow .chev { width: 15px; height: 15px; color: var(--dim); stroke-width: 2.2; }
  .pill.small { height: 32px; font-size: 14px; padding: 0 12px 0 9px; }
  .pill.small .g { width: 16px; height: 16px; }
  .pill.danger { color: var(--red); }
  .pill:disabled { opacity: .4; cursor: default; }
  .filterbar { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 12px; }
  .search { flex: 1 1 240px; display: flex; align-items: center; gap: 8px; height: 36px; padding: 0 12px;
            border-radius: 10px; background: var(--fill); }
  .search .g { width: 17px; height: 17px; color: var(--dim); }
  .search input { font-size: 15px; }
  .search input::-webkit-search-cancel-button { filter: grayscale(1); }
  .fchips { display: flex; gap: 6px; overflow-x: auto; scrollbar-width: none; }
  .fchip { height: 32px; padding: 0 12px; border: 0; border-radius: 16px; background: var(--fill); color: var(--text);
           font-size: 14px; font-weight: 500; white-space: nowrap; cursor: pointer; display: inline-flex;
           align-items: center; gap: 6px; }
  .fchip span { color: var(--dim); font-weight: 600; }
  .fchip.on { background: var(--text); color: var(--bg); }
  .fchip.on span { color: var(--bg); opacity: .7; }
  .sort { display: flex; align-items: center; gap: 4px; height: 32px; padding: 0 4px 0 10px; border-radius: 16px;
          background: var(--fill); color: var(--blue); cursor: pointer; }
  .sort .g { width: 16px; height: 16px; }
  .sort select { font: inherit; font-size: 14px; font-weight: 600; color: inherit; background: none; border: 0;
                 outline: 0; cursor: pointer; padding-right: 4px; }
  .sort option { color: initial; }
  .plist { overflow: hidden; }
  .rows { margin-top: -1px; }
  .prow { display: flex; align-items: flex-start; position: relative; }
  .prow[hidden] { display: none; }
  .prow::before { content: ""; position: absolute; top: 0; left: 66px; right: 0; border-top: .5px solid var(--line); }
  .pick { display: none; flex: none; width: 44px; height: 60px; align-items: center; justify-content: center; }
  .pick input { width: 20px; height: 20px; accent-color: var(--blue); cursor: pointer; }
  .selecting .pick { display: flex; }
  .prow details { flex: 1; min-width: 0; }
  .prow summary { list-style: none; display: flex; align-items: center; gap: 12px; padding: 10px 14px; cursor: pointer;
                  min-height: 60px; }
  .prow summary::-webkit-details-marker { display: none; }
  .prow summary:hover { background: rgba(120,120,128,.08); }
  .avatar { width: 40px; height: 40px; border-radius: 50%; background: linear-gradient(160deg, #a1a1a6, #636366);
            color: #fff; display: grid; place-items: center; font-weight: 600; font-size: 15px; flex: none; }
  .pname { flex: 1; min-width: 0; display: flex; align-items: center; gap: 8px; }
  .pname .name { font-size: 17px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .chip { font-size: 12px; font-weight: 600; padding: 2px 8px; border-radius: 10px; color: var(--green);
          background: rgba(52,199,89,.16); white-space: nowrap; }
  .chip.guest { color: var(--orange); background: rgba(255,149,0,.16); }
  .pmeta { display: grid; grid-template-columns: 15px 26px 60px; align-items: center; column-gap: 4px;
           font-size: 14px; white-space: nowrap; }
  .pmeta .g { width: 15px; height: 15px; color: var(--dim); }
  .pmeta .dim { color: var(--dim); text-align: right; }
  .pmeta .none { grid-column: 1 / -1; }
  .chev { width: 16px; height: 16px; color: var(--dim); transition: transform .15s; }
  details[open] .chev { transform: rotate(90deg); }
  .pbody { padding: 0 14px 12px 66px; }
  .pbody ul { list-style: none; margin: 0 0 10px; padding: 0; }
  .pbody li { display: flex; align-items: center; gap: 12px; padding: 8px 0; border-top: .5px solid var(--line); }
  .pbody li > .g { color: var(--dim); width: 18px; height: 18px; }
  .dname { flex: 1; min-width: 0; font-size: 15px; overflow-wrap: anywhere; }
  .seen { font-size: 13px; color: var(--dim); white-space: nowrap; }
  .pbody li.none { color: var(--dim); font-size: 14px; }
  .pacts { display: flex; gap: 8px; flex-wrap: wrap; }
  .empty { color: var(--dim); text-align: center; margin: 0; padding: 22px; }
  .more { margin: 12px auto 0; display: flex; }
  .more .down { transform: rotate(90deg); }
  .bulkbar { position: fixed; left: 50%; bottom: 18px; transform: translateX(-50%); display: none; align-items: center;
             gap: 10px; padding: 8px 8px 8px 16px; border-radius: 22px; box-shadow: 0 8px 30px rgba(0,0,0,.45);
             background: color-mix(in srgb, var(--card) 88%, transparent); backdrop-filter: blur(20px);
             -webkit-backdrop-filter: blur(20px); z-index: 5; }
  .selecting .bulkbar, body.selecting .bulkbar { display: flex; }
  #picked { font-size: 15px; font-weight: 600; white-space: nowrap; }
  .addresses { overflow: hidden; }
  .arow { display: flex; align-items: center; gap: 12px; padding: 0 12px 0 16px; min-height: 48px; }
  .arow + .arow { border-top: .5px solid var(--line); }
  .arow > .g { color: var(--dim); width: 20px; height: 20px; }
  .alabel { font-size: 15px; white-space: nowrap; }
  .avalue { flex: 1; min-width: 0; text-align: right; font: 14px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
            color: var(--dim); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .avalue.unset { font-family: inherit; }
  [data-copy] .c2, [data-copy].copied .c1 { display: none; }
  [data-copy].copied .c2 { display: block; color: var(--green); }
  dialog { border: 0; padding: 18px; width: min(92vw, 380px); color: var(--text); }
  dialog::backdrop { background: rgba(0,0,0,.55); }
  .sheethead { display: flex; align-items: center; justify-content: space-between; margin-bottom: 14px; }
  h3 { margin: 0; font-size: 20px; font-weight: 700; }
  dialog .field { display: flex; align-items: center; gap: 12px; padding: 0 14px; height: 48px; background: var(--fill);
                  margin-bottom: 16px; }
  dialog .field .g { color: var(--dim); width: 20px; height: 20px; }
  .seg { display: flex; gap: 2px; padding: 2px; margin: -4px 0 16px; border-radius: 10px; background: var(--fill); }
  .seg label { flex: 1; cursor: pointer; }
  .seg input { position: absolute; opacity: 0; pointer-events: none; }
  .seg span { display: flex; align-items: center; justify-content: center; gap: 6px; height: 36px; border-radius: 8px;
              font-size: 14px; font-weight: 600; color: var(--dim); }
  .seg span .g { width: 17px; height: 17px; }
  .seg input:checked + span { background: var(--card); color: var(--text); box-shadow: 0 1px 4px rgba(0,0,0,.25); }
  .seg input:focus-visible + span { outline: 2px solid var(--blue); }
  .wide { width: 100%; justify-content: center; height: 48px; border-radius: 14px; font-size: 17px; }
  @media (max-width: 640px) {
    .grid { grid-template-columns: repeat(2, 1fr); }
    .grid.tools { grid-template-columns: repeat(4, 1fr); gap: 8px; }
    .tool { font-size: 11px; padding: 14px 2px 11px; }
    .tool .g { width: 26px; height: 26px; }
    .avalue { font-size: 13px; }
    .headacts .pill span { display: none; }
    .headacts .pill { padding: 0; width: 36px; justify-content: center; }
    .search { flex-basis: 100%; }
    .fchips { flex: 1; }
    .pname { flex-direction: column; align-items: flex-start; gap: 2px; } /* the chip under the name: names fit */
    .pname .name { max-width: 100%; }
    .pname .chip { font-size: 11px; padding: 1px 6px; }
    .pbody { padding-left: 14px; }
    .bulkbar { width: calc(100% - 24px); justify-content: space-between; }
  }
"""
    script = """<script>
  const rows = [...document.querySelectorAll(".prow")];
  const list = document.getElementById("people");
  const PAGE = 100;
  let filter = "all", shown = PAGE;
  const compare = {
    name: (a, b) => a.dataset.name.localeCompare(b.dataset.name),
    seen: (a, b) => b.dataset.seen - a.dataset.seen,
    new: (a, b) => b.dataset.created - a.dataset.created,
  };
  function apply() {
    const q = document.getElementById("q").value.trim().toLowerCase();
    const by = compare[document.getElementById("sort").value];
    const sorted = rows.slice().sort((a, b) => (b.dataset.owner ? 1 : 0) - (a.dataset.owner ? 1 : 0) || by(a, b));
    let matches = 0;
    for (const r of sorted) {
      const ok = (!q || r.dataset.search.includes(q))
        && (filter === "all" || (filter === "idle" ? r.dataset.idle === "1" : r.dataset.role === filter));
      r.hidden = !ok || matches >= shown;
      if (ok) matches++;
      list.appendChild(r);
    }
    document.getElementById("empty").hidden = matches > 0;
    const more = document.getElementById("more");
    more.hidden = matches <= shown;
    more.querySelector("span").textContent = "Show " + Math.max(0, Math.min(PAGE, matches - shown)) + " More";
    picked();
  }
  function picked() {
    const n = document.querySelectorAll(".pick input:checked").length;
    document.getElementById("picked").textContent = n + " Selected";
    document.getElementById("bulk-remove").disabled = n === 0;
    return n;
  }
  document.getElementById("q").addEventListener("input", () => { shown = PAGE; apply(); });
  document.getElementById("sort").addEventListener("change", apply);
  document.getElementById("more").addEventListener("click", () => { shown += PAGE; apply(); });
  document.addEventListener("change", (e) => { if (e.target.closest(".pick")) picked(); });
  document.addEventListener("click", (e) => {
    const f = e.target.closest("[data-filter]");
    if (f) {
      document.querySelectorAll("[data-filter]").forEach((c) => c.classList.toggle("on", c === f));
      filter = f.dataset.filter; shown = PAGE; apply();
    }
    if (e.target.closest("[data-select]")) {
      const on = document.body.classList.toggle("selecting");
      if (!on) document.querySelectorAll(".pick input:checked").forEach((c) => { c.checked = false; });
      picked();
    }
    if (e.target.closest("[data-pick-all]")) {
      rows.filter((r) => !r.hidden).forEach((r) => { const c = r.querySelector(".pick input"); if (c) c.checked = true; });
      picked();
    }
    const open = e.target.closest("[data-open]");
    if (open) document.getElementById(open.dataset.open).showModal();
    const close = e.target.closest("[data-close]");
    if (close) close.closest("dialog").close();
    const rename = e.target.closest("[data-rename]");
    if (rename) {
      const dialog = document.getElementById("rename"), form = dialog.querySelector("form");
      form.person.value = rename.dataset.rename;
      form.elements.name.value = rename.dataset.name;
      dialog.showModal(); form.elements.name.select();
    }
    const copy = e.target.closest("[data-copy]");
    if (copy) {
      const done = () => { copy.classList.add("copied"); setTimeout(() => copy.classList.remove("copied"), 1200); };
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(copy.dataset.copy).then(done);
      } else {  // a home address over plain http: no clipboard API
        const area = document.createElement("textarea");
        area.value = copy.dataset.copy; area.style.position = "fixed"; area.style.opacity = "0";
        document.body.appendChild(area); area.select();
        try { document.execCommand("copy"); done(); } catch (err) {}
        area.remove();
      }
    }
  });
  // Names come from people and their devices: the question reads them as text, never as code
  document.addEventListener("submit", (e) => {
    if (e.target.id === "bulk") {
      const n = picked();
      const ask = "Remove " + n + (n === 1 ? " person" : " people") + "? Their devices lose this server and its downloads.";
      if (!n || !confirm(ask)) e.preventDefault();
      return;
    }
    const ask = (e.submitter && e.submitter.dataset.confirm) || e.target.dataset.confirm;
    if (ask && !confirm(ask)) e.preventDefault();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && document.body.classList.contains("selecting") && !document.querySelector("dialog[open]")) {
      document.body.classList.remove("selecting");
    }
  });
  if (new URLSearchParams(location.search).has("invite")) document.getElementById("invite").showModal();
  apply();
</script>"""
    return shell(f"{name} · Panelhouse", body, style, script)


def update_button(current, newest):
    if not update_available(current, newest):
        return ""
    name = newest.lstrip("v")
    return (f'<a class="iconbtn update" href="{RELEASES}/latest" target="_blank" rel="noopener" '
            f'title="Panelhouse {esc(name)} is out" aria-label="Update to Panelhouse {esc(name)}">{glyph("download")}</a>')


def version_line(current):
    if version_tuple(current):
        return f'<p class="version"><a href="{RELEASES}/tag/v{esc(current)}">{t("Panelhouse " + current)}</a></p>'
    return f'<p class="version">{t("Panelhouse " + current)}</p>'


def duplicates_row(count):
    if not count:
        return ""
    return (f'<a class="card navrow" href="{CONSOLE}/duplicates" title="Duplicate series">{glyph("copy")}{t("Duplicates")}'
            f'<span class="n">{t(f"{count:,}")}</span>{glyph("chevron", "chev")}</a>')


def duplicates_page(history, checked, dry_run, now):
    """The duplicate check's report, newest first: which copy was kept, which one goes (or would go)."""
    def row(h):
        kept, gone = h.get("kept") or {}, h.get("removed") or {}
        verb, cls = ("Would remove", "would") if h.get("dryRun") else ("Removed", "gone")
        return f"""<li class="drow"><div class="dtext"><span class="dtitle">{esc(str(h.get("title", "")))}</span>
      <span class="dsub"><b class="keep">Kept</b> {esc(str(kept.get("source", "")))} · {int(kept.get("chapters") or 0):,} ch</span>
      <span class="dsub"><b class="{cls}">{verb}</b> {esc(str(gone.get("source", "")))} · {int(gone.get("chapters") or 0):,} ch</span></div>
      <span class="when">{esc(ago(h.get("at"), now, short=True))}</span></li>"""

    rows = "".join(row(h) for h in history) or '<li class="empty">No duplicates found.</li>'
    chip = '<span class="chip report">Report Only</span>' if dry_run else '<span class="chip">Automatic</span>'
    foot = ('<p class="foot">Nothing is removed while <code>DEDUPE_DRY_RUN</code> is on. Set it to <code>false</code> in '
            '<code>.env</code> to keep the best copy and remove the others.</p>') if dry_run else ""
    body = f"""<main id="main" class="dups">
  <a class="back" href="{CONSOLE}/">{glyph("back")}{t(connect.settings.name)}</a>
  <div class="dhead"><h1>Duplicates</h1>{chip}</div>
  <p class="status">{"Checked " + esc(ago(checked, now)) if checked else "Not checked yet"}</p>
  <ul class="card list">{rows}</ul>
  {foot}
</main>"""
    style = """
  .back { display: inline-flex; align-items: center; gap: 2px; color: var(--blue); font-size: 17px; margin: 0 0 14px -6px; }
  .back .g { width: 24px; height: 24px; }
  .dhead { display: flex; align-items: center; gap: 10px; }
  .dhead h1 { font-size: 28px; font-weight: 700; margin: 0; letter-spacing: -.01em; }
  .chip { font-size: 12px; font-weight: 600; padding: 2px 8px; border-radius: 10px; color: var(--green);
          background: rgba(52,199,89,.16); }
  .chip.report { color: var(--orange); background: rgba(255,149,0,.16); }
  .status { margin: 4px 0 18px; color: var(--dim); font-size: 14px; }
  .list { list-style: none; margin: 0; padding: 0; overflow: hidden; }
  .drow { display: flex; align-items: flex-start; gap: 12px; padding: 12px 16px; }
  .drow + .drow { border-top: .5px solid var(--line); }
  .dtext { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
  .dtitle { font-size: 17px; font-weight: 600; overflow-wrap: anywhere; }
  .dsub { color: var(--dim); font-size: 14px; overflow-wrap: anywhere; }
  .dsub b { font-weight: 600; }
  .keep { color: var(--green); } .would { color: var(--orange); } .gone { color: var(--red); }
  .when { color: var(--dim); font-size: 14px; flex: none; }
  .empty { padding: 18px 16px; color: var(--dim); text-align: center; }
  .foot { color: var(--dim); font-size: 13px; margin: 10px 16px 0; line-height: 1.45; }
  .foot code { font: 12px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
"""
    return shell(f"Duplicates · {connect.settings.name}", body, style)


def qr_page(link, code, heading, minutes, role=None, renewable=False):
    """A QR code that adds the server to the app."""
    # omitsize: a viewBox instead of a fixed size, so the code scales to its box without being cropped
    qr = segno.make(link, error="m").svg_inline(scale=6, border=2, dark="#000", light="#fff", omitsize=True)
    good_for = f"{int(minutes)} min" if minutes < 120 else f"{round(minutes / 1440) or 1} days" \
        if minutes >= 1440 else f"{round(minutes / 60)} h"
    top = f'<h2>{esc(heading)}</h2>' + (f'<span class="chip {role}">{"Guest" if role == "guest" else "Full Access"}</span>'
                                       if role else "")
    again = f'<a class="pill" href="">{glyph("qr")}{t("New Code")}</a>' if renewable else ""
    body = f"""<main id="main" class="qrpage">
  <a class="back" href="{CONSOLE}/">{glyph("back")}{t(connect.settings.name)}</a>
  <div class="card panel">
    <div class="top">{top}</div>
    <div class="qr">{qr}</div>
    <div class="code">{esc(code[:4])}-{esc(code[4:])}</div>
    <div class="todo">
      <a class="pill primary wide" href="{esc(link)}">{glyph("open")}{t("Open in Panelhouse")}</a>
      <p class="small">One use · {good_for}</p>
    </div>
    <div class="done"><p class="added">{glyph("check")}Added</p>{again}</div>
  </div>
</main>"""
    style = """
  main.qrpage { width: min(100%, 420px); }
  .back { display: inline-flex; align-items: center; gap: 2px; color: var(--blue); font-size: 17px; margin: 0 0 14px -6px; }
  .back .g { width: 24px; height: 24px; }
  .panel { padding: 18px; text-align: center; }
  .top { display: flex; justify-content: center; align-items: center; gap: 8px; }
  .top h2 { font-size: 20px; margin: 0; }
  .chip { font-size: 12px; font-weight: 600; padding: 2px 8px; border-radius: 10px; color: var(--green);
          background: rgba(52,199,89,.16); }
  .chip.guest { color: var(--orange); background: rgba(255,149,0,.16); }
  .qr { margin: 18px auto 12px; width: min(250px, 100%); padding: 12px; border-radius: 18px; background: #fff; }
  .qr svg { width: 100%; height: auto; display: block; }
  .code { font: 600 20px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; letter-spacing: 3px; margin-bottom: 16px; }
  .wide { width: 100%; justify-content: center; height: 48px; border-radius: 14px; font-size: 17px; }
  .small { color: var(--dim); font-size: 13px; margin: 10px 0 0; }
  .done { display: none; }
  .added { display: flex; align-items: center; justify-content: center; gap: 6px; color: var(--green);
           font-weight: 600; font-size: 17px; margin: 4px 0 12px; }
  .claimed .qr, .claimed .code { opacity: .2; }
  .claimed .todo { display: none; }
  .claimed .done { display: block; }
"""
    script = f"""<script>
  const code = {json.dumps(code)};
  const poll = setInterval(async () => {{
    try {{
      const r = await fetch("{CONSOLE}/status?code=" + code, {{cache: "no-store"}});
      const s = (await r.json()).state;
      if (s === "claimed") {{ document.getElementById("main").classList.add("claimed"); clearInterval(poll); }}
      if (s === "expired" && {json.dumps(renewable)}) location.reload();
    }} catch (e) {{}}
  }}, 2000);
</script>"""
    return shell(f"Add a Device · {connect.settings.name}", body, style, script)


class Console:
    """Pages under CONSOLE on the hub's port. `handle` gets the HubProxy request and its (already read) body."""

    def __init__(self, hub, clock=time.time, state=suwayomi_state, data_dir=None, dedupe_dry_run=True,
                 release=None, latest=latest_release):
        self.hub = hub
        self.release = release or RELEASE
        self.latest = latest  # asks for the newest release's tag
        self.newest = (0, None)  # (when asked, tag)
        self.asking = False
        self.data_dir = data_dir  # the feed's folder, holding the dedupe's duplicates.json
        self.dedupe_dry_run = dedupe_dry_run
        self.clock = clock
        self.state = state
        self.lock = threading.Lock()
        self.saved = (0, None)  # (when counted, chapters saved)
        self.counting = False

    def saved_chapters(self):
        """The last count of saved chapters (None before the first); recounted in the background when stale."""
        with self.lock:
            counted, value = self.saved
            stale = self.clock() - counted > SAVED_MINUTES * 60 and not self.counting
            if stale:
                self.counting = True
        if stale:
            def count():
                data = self.state(self.hub, timeout=60, query=SAVED_QUERY)
                with self.lock:
                    total = ((data or {}).get("downloaded") or {}).get("totalCount")
                    self.saved = (self.clock(), total if total is not None else self.saved[1])
                    self.counting = False
            threading.Thread(target=count, daemon=True).start()
        return value

    def newest_release(self):
        """The newest release's tag: asked in the background once a day. None until then, on builds that aren't
        releases (dev, branches), or with UPDATE_CHECK off."""
        if not UPDATE_CHECK or not version_tuple(self.release):
            return None
        with self.lock:
            asked, tag = self.newest
            due = self.clock() - asked > 86400 and not self.asking
            if due:
                self.asking = True
        if due:
            def ask():
                found = self.latest()
                with self.lock:
                    self.newest = (self.clock(), found or self.newest[1])
                    self.asking = False
            threading.Thread(target=ask, daemon=True).start()
        return tag

    def duplicates(self):
        """(the duplicate check's history, newest first; when it last ran) from duplicates.json."""
        if not self.data_dir:
            return [], None
        path = os.path.join(self.data_dir, "duplicates.json")
        try:
            with open(path, encoding="utf-8") as f:
                history = json.load(f)
            return [h for h in reversed(history) if isinstance(h, dict)], os.path.getmtime(path)
        except (OSError, ValueError, TypeError):
            return [], None

    # -- requests

    def handle(self, h, body):
        path, _, query = h.path.partition("?")
        params = {k: v[0] for k, v in urllib.parse.parse_qs(query).items()}
        sub = path[len(CONSOLE):] or "/"
        if sub == "/login":
            if h.command == "POST":
                return self.sign_in(h, body)
            return h.respond(200, "text/html; charset=utf-8",
                             login_page(safe_next(params.get("next"))).encode())
        if sub == "/logout":
            return h.redirect(CONSOLE + "/login", {"Set-Cookie": self._cookie(h, "", 0)})
        if sub == "/ping":
            return h.respond(200, "application/json", json.dumps({"panelhouse": self.hub.setting("instance")}).encode())
        role, _, _ = signed_in(self.hub, h.headers, address_of(h))
        if role == "locked":
            return h.respond(429, "application/json", json.dumps({"error": LOCKED}).encode(),
                             {"Retry-After": str(LOGIN_WINDOW)})
        if role != "admin":
            if h.command in ("GET", "HEAD") and (sub in ("/", "/connect", "/duplicates") or sub.startswith("/setup")):
                return h.redirect(f"{CONSOLE}/login?next=" + urllib.parse.quote(h.path, safe=""))
            return h.respond(401, "application/json", b'{"error": "Sign in."}')
        if sub == "/setup" or sub.startswith("/setup/"):
            import walkthrough  # it builds on this module
            return walkthrough.handle(self, h, body, sub)
        if sub == "/" and h.command in ("GET", "HEAD"):
            import walkthrough
            if walkthrough.is_fresh(self.hub):  # a new server: set it up first
                return h.redirect(CONSOLE + "/setup")
            server, feed = connect.addresses_here(h.headers)
            page = overview_page(self.state(self.hub), self.hub.people(), self.hub.csrf(), self.clock(),
                                 (server, feed, connect.settings.away_server, connect.settings.away_feed), self.saved_chapters(),
                                 len(self.duplicates()[0]), (self.release, self.newest_release()))
            return h.respond(200, "text/html; charset=utf-8", page.encode())
        if sub == "/duplicates" and h.command in ("GET", "HEAD"):
            history, checked = self.duplicates()
            page = duplicates_page(history, checked, self.dedupe_dry_run, self.clock())
            return h.respond(200, "text/html; charset=utf-8", page.encode())
        if sub == "/connect" and h.command in ("GET", "HEAD"):
            if params.get("guest") == "1":  # a guest is always someone with a name: the Invite sheet
                return h.redirect(CONSOLE + "/?invite=1")
            code = self.hub.new_invite("full", person=OWNER, minutes=connect.CODE_MINUTES)
            return self._qr(h, code, False, "Your Device", connect.CODE_MINUTES, role="full", renewable=True)
        if sub == "/status":
            return h.respond(200, "application/json",
                             json.dumps({"state": self.hub.invite_state(params.get("code", ""))}).encode())
        if sub == "/action" and h.command == "POST":
            return self.action(h, body)
        return h.respond(404, "text/plain; charset=utf-8", b"Not here.")

    def sign_in(self, h, body):
        form = {k: v[0] for k, v in urllib.parse.parse_qs(body.decode("utf-8", "replace")).items()}
        next_path = safe_next(form.get("next"))
        username = form.get("username", "")
        if not same_origin(h.headers):
            return h.respond(403, "text/plain; charset=utf-8", b"That form is from another site.")
        login = base64.b64encode(f"{username}:{form.get('password', '')}".encode()).decode()
        # The hub's limit: wrong passwords here and in Basic headers anywhere count together
        result = self.hub.check_basic("Basic " + login, address_of(h))
        if result == "locked":
            page = login_page(next_path, "Too many tries. Wait a few minutes.", username)
            return h.respond(429, "text/html; charset=utf-8", page.encode(), {"Retry-After": str(LOGIN_WINDOW)})
        if result != "admin":
            page = login_page(next_path, "Wrong username or password.", username)
            return h.respond(401, "text/html; charset=utf-8", page.encode())
        return h.redirect(next_path, {"Set-Cookie": self.session_cookie(h)})

    def action(self, h, body):
        hub = self.hub
        lists = urllib.parse.parse_qs(body.decode("utf-8", "replace"))
        form = {k: v[0] for k, v in lists.items()}
        if not hmac.compare_digest(form.get("csrf", ""), hub.csrf()) or not same_origin(h.headers):
            return h.respond(403, "text/plain; charset=utf-8", b"That form is out of date. Reload the page.")
        action = form.get("action")
        if "do" in form:  # a row's button on the shared form: "revoke:12", "remove:5", "device:5"
            action, _, target = form["do"].partition(":")
            form["device" if action == "revoke" else "person"] = target

        def number(key):
            value = form.get(key, "")
            return int(value) if value.isdigit() else 0

        if action == "rename":
            hub.rename(number("person"), form.get("name"))
        elif action == "revoke":
            hub.revoke(number("device"))
        elif action == "remove":
            hub.remove(number("person"))
        elif action == "remove_many":
            for person in lists.get("person", []):
                if person.isdigit():
                    hub.remove(int(person))
        elif action in ("invite", "device"):
            minutes = connect.INVITE_HOURS * 60
            if action == "invite":
                if not (form.get("name") or "").strip():
                    return h.redirect(CONSOLE + "/?invite=1")
                guest = form.get("role") != "full"
                code = hub.new_invite("guest" if guest else "full", name=form.get("name"), minutes=minutes)
                heading, role = form["name"].strip()[:60], "guest" if guest else "full"
            else:
                person = next((p for p in hub.people() if p["id"] == number("person")), None)
                if not person:
                    return h.redirect(CONSOLE + "/")
                guest = person["role"] == "guest"
                code = hub.new_invite(person["role"], person=person["id"], minutes=minutes)
                heading, role = person["name"], person["role"]
            return self._qr(h, code, guest, heading, minutes, role=role)
        return h.redirect(CONSOLE + "/")

    # -- helpers

    def gql(self, query, variables=None, timeout=20):
        """Suwayomi's answer (data) to a query or mutation, or None when it fails."""
        login = base64.b64encode(f"{self.hub.admin_user}:{self.hub.admin_password}".encode()).decode()
        request = urllib.request.Request(
            HUB_UPSTREAM + "/api/graphql", data=json.dumps({"query": query, "variables": variables or {}}).encode(),
            headers={"Content-Type": "application/json", "Authorization": "Basic " + login})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                answer = json.load(response)
        except (OSError, ValueError):
            return None
        return None if answer.get("errors") else answer.get("data")

    def session_cookie(self, h):
        return self._cookie(h, self.hub.new_session(), SESSION_DAYS * 86400)

    def _qr(self, h, code, guest, heading, minutes, role=None, renewable=False):
        server, feed = connect.addresses_here(h.headers)
        link = connect.app_link(server, feed, code, guest)
        return h.respond(200, "text/html; charset=utf-8",
                         qr_page(link, code, heading, minutes, role=role, renewable=renewable).encode())

    @staticmethod
    def _cookie(h, value, max_age):
        secure = "; Secure" if h.headers.get("X-Forwarded-Proto", "").lower() == "https" else ""
        return f"{SESSION_COOKIE}={value}; Path=/; Max-Age={max_age}; HttpOnly; SameSite=Lax{secure}"
