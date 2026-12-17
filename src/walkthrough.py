"""First-time setup on the console, step by step: /panelhouse/setup/<step> (see console.py).

  name        what the app and the console call this server
  password    the admin login (the console, Paperback); Suwayomi keeps its own inside Docker
  away        how phones reach it away from home: not at all, or an address of your own (a reverse proxy, a
              tunnel) checked to reach this very server before it's saved
  extensions  the repositories Suwayomi installs sources from
  device      a QR code that adds your iPhone, then the overview

A new server (nobody has a device yet) opens here after the first sign-in; Setup on the overview reruns it.
"""
import json
import urllib.error
import urllib.parse
import urllib.request

import segno

import connect
from console import esc, glyph, shell, suwayomi_state, t
from hub import CONSOLE, OWNER, same_origin

STEPS = [
    ("name", "server", "Name", "What the app calls this server."),
    ("password", "key", "Password", "For this console and Paperback."),
    ("away", "globe", "Away from Home", "How phones reach it outside your home."),
    ("extensions", "puzzle", "Extensions", "Where Suwayomi installs sources from."),
    ("device", "qr", "Your Device", "Scan it with your iPhone's Camera."),
]
NAMES = [s[0] for s in STEPS]
MIN_PASSWORD = 10

REPOS = "{ extensionStores { nodes { name indexUrl } } }"
ADD_REPO = "mutation($url: String!) { addExtensionStore(input: {indexUrl: $url}) { clientMutationId } }"
REMOVE_REPO = "mutation($url: String!) { removeExtensionStore(input: {indexUrl: $url}) { clientMutationId } }"


def is_fresh(hub):
    """Nobody has a device yet: a new server, sent to the setup after the first sign-in."""
    return not hub.setting("setup_done") and not any(p["devices"] for p in hub.people())


def reaches(url, path, instance, timeout=8):
    """(ok, what) for whether this address answers as this very server."""
    try:
        request = urllib.request.Request(url.rstrip("/") + path, headers={"User-Agent": "Panelhouse-Setup/1"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            answer = json.load(response)
    except urllib.error.HTTPError as error:
        return False, f"Answers, but not as Panelhouse ({error.code})"
    except (OSError, ValueError):
        return False, "No answer"
    if answer.get("panelhouse") == instance:
        return True, "Reaches this server"
    return False, "Reaches another server"


def clean_url(value):
    value = (value or "").strip().rstrip("/")
    parts = urllib.parse.urlsplit(value)
    return value if parts.scheme in ("http", "https") and parts.netloc and not parts.query else None


STYLE = """
  main.setup { width: min(100%, 520px); }
  .steps { display: flex; align-items: center; justify-content: center; margin: 4px 0 20px; }
  .steps a { width: 36px; height: 36px; border-radius: 50%; display: grid; place-items: center; background: var(--fill);
             color: var(--dim); flex: none; }
  .steps a .g { width: 18px; height: 18px; }
  .steps a.done { color: var(--green); }
  .steps a.on { background: var(--blue); color: #fff; }
  .steps i { width: 22px; height: 2px; background: var(--fill); }
  .panel { padding: 26px 22px 22px; text-align: center; }
  .big { width: 64px; height: 64px; border-radius: 16px; background: var(--fill); display: grid; place-items: center;
         margin: 0 auto 14px; }
  .big .g { width: 34px; height: 34px; stroke-width: 1.6; }
  .panel h1 { font-size: 26px; font-weight: 700; margin: 0; }
  .lead { color: var(--dim); font-size: 15px; margin: 6px 0 22px; }
  .panel form { text-align: left; }
  .fields { background: var(--fill); border-radius: 12px; overflow: hidden; margin-bottom: 14px; }
  .field { display: flex; align-items: center; gap: 12px; padding: 0 14px; min-height: 50px; }
  .field + .field { border-top: .5px solid var(--line); }
  .field > .g { color: var(--dim); width: 20px; height: 20px; }
  .field .label { width: 92px; flex: none; font-size: 15px; color: var(--dim); }
  .wide { width: 100%; justify-content: center; height: 50px; border-radius: 14px; font-size: 17px; }
  .row2 { display: flex; gap: 10px; }
  .row2 > * { flex: 1; }
  .error { color: var(--red); font-size: 14px; margin: 0 0 12px; text-align: center; }
  .later { display: flex; justify-content: center; gap: 18px; margin-top: 16px; font-size: 15px; }
  .later a, .later button { color: var(--blue); background: none; border: 0; padding: 0; cursor: pointer; font-size: 15px; }
  .choice { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 14px; }
  .choice label { cursor: pointer; }
  .choice input { position: absolute; opacity: 0; pointer-events: none; }
  .choice span { display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 14px 6px;
                 border-radius: 12px; background: var(--fill); font-size: 14px; font-weight: 600; color: var(--dim);
                 border: 2px solid transparent; }
  .choice span .g { width: 26px; height: 26px; }
  .choice input:checked + span { color: var(--text); border-color: var(--blue); }
  .choice input:focus-visible + span { outline: 2px solid var(--blue); }
  .when { display: none; }
  .when.on { display: block; }
  .result { display: flex; align-items: center; gap: 8px; font-size: 14px; margin: -6px 0 12px; justify-content: center; }
  .result .g { width: 18px; height: 18px; }
  .result.ok { color: var(--green); } .result.bad { color: var(--orange); }
  .repos { list-style: none; margin: 0 0 14px; padding: 0; background: var(--fill); border-radius: 12px; overflow: hidden;
           text-align: left; }
  .repos li { display: flex; align-items: center; gap: 10px; padding: 8px 8px 8px 14px; min-height: 48px; }
  .repos li + li { border-top: .5px solid var(--line); }
  .repos li > .g { width: 20px; height: 20px; color: var(--dim); }
  .repos .rname { flex: 1; min-width: 0; }
  .repos .rname b { display: block; font-weight: 600; font-size: 15px; }
  .repos .rname span { display: block; font-size: 12px; color: var(--dim); overflow: hidden; text-overflow: ellipsis;
                       white-space: nowrap; }
  .repos li.none { color: var(--dim); justify-content: center; font-size: 14px; }
  .qr { margin: 0 auto 12px; width: min(240px, 100%); padding: 12px; border-radius: 18px; background: #fff; }
  .qr svg { width: 100%; height: auto; display: block; }
  .code { font: 600 20px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; letter-spacing: 3px;
          margin-bottom: 16px; text-align: center; }
  .added { display: none; align-items: center; justify-content: center; gap: 6px; color: var(--green); font-weight: 600;
           margin: 0 0 12px; }
  .added .g { width: 20px; height: 20px; }
  .claimed .added { display: flex; }
  .claimed .qr, .claimed .code { opacity: .2; }
"""


def page(hub, step, inner, error=None):
    index = NAMES.index(step)
    _, icon, title, lead = STEPS[index]
    marks = []
    for i, (name, step_icon, step_title, _) in enumerate(STEPS):
        state = "on" if i == index else "done" if i < index else ""
        marks.append(f'<a class="{state}" href="{CONSOLE}/setup/{name}" title="{esc(step_title)}" '
                     f'aria-label="{esc(step_title)}">{glyph("check" if i < index else step_icon)}</a>')
    message = f'<p class="error" role="alert">{esc(error)}</p>' if error else ""
    body = f"""<main class="setup" id="main">
  <nav class="steps" aria-label="Setup steps">{'<i></i>'.join(marks)}</nav>
  <div class="card panel">
    <span class="big">{glyph(icon)}</span>
    <h1>{esc(title)}</h1>
    <p class="lead">{esc(lead)}</p>
    {message}
    {inner}
  </div>
  <form method="post" action="{CONSOLE}/setup/done" class="later">
    <input type="hidden" name="csrf" value="{hub.csrf()}">
    <button title="Finish later; Setup on the overview comes back here">Set Up Later</button></form>
</main>"""
    script = """<script>
  // Show the fields for the choice that's picked
  const sync = () => document.querySelectorAll("[data-when]").forEach((el) => {
    const picked = document.querySelector("input[name=kind]:checked");
    el.classList.toggle("on", !!picked && picked.value === el.dataset.when);
    el.querySelectorAll("input").forEach((i) => { i.disabled = !el.classList.contains("on"); });
  });
  document.addEventListener("change", sync); sync();
</script>"""
    return shell(f"Setup · {connect.settings.name}", body, STYLE, script)


def hidden(hub):
    return f'<input type="hidden" name="csrf" value="{hub.csrf()}">'


def next_link(step):
    index = NAMES.index(step)
    return f"{CONSOLE}/setup/{NAMES[index + 1]}" if index + 1 < len(NAMES) else f"{CONSOLE}/"


def buttons(step, primary="Continue", skip=True):
    later = f'<a class="pill wide" href="{next_link(step)}">{t("Skip")}</a>' if skip else ""
    return f'<div class="row2">{later}<button class="pill primary wide" name="go" value="save">{esc(primary)}</button></div>'


# -- the steps

def name_step(hub, error=None, value=None):
    inner = f"""<form method="post">{hidden(hub)}
      <div class="fields"><label class="field">{glyph("server")}<input type="text" name="name" maxlength="40" required
        value="{esc(value if value is not None else connect.settings.name)}" aria-label="Name" autocomplete="off"></label></div>
      {buttons("name", skip=False)}</form>"""
    return page(hub, "name", inner, error)


def password_step(hub, error=None, user=None):
    inner = f"""<form method="post">{hidden(hub)}
      <div class="fields">
        <label class="field">{glyph("person")}<input type="text" name="user" required maxlength="60" autocomplete="username"
          value="{esc(user if user is not None else hub.login_user)}" aria-label="Username" autocapitalize="none" spellcheck="false"></label>
        <label class="field">{glyph("key")}<input type="password" name="password" required minlength="{MIN_PASSWORD}"
          placeholder="New password" aria-label="New password" autocomplete="new-password"></label>
        <label class="field">{glyph("key")}<input type="password" name="again" required minlength="{MIN_PASSWORD}"
          placeholder="Again" aria-label="New password again" autocomplete="new-password"></label>
      </div>
      {buttons("password", "Change Password")}</form>"""
    return page(hub, "password", inner, error)


def away_step(hub, error=None, form=None, results=None):
    settings = connect.settings
    kind = (form or {}).get("kind") or ("address" if settings.away_kind == "address" else "home")
    server = (form or {}).get("server", settings.away_server)
    feed = (form or {}).get("feed", settings.away_feed)

    def choice(value, icon, label, tip):
        return f"""<label title="{esc(tip)}"><input type="radio" name="kind" value="{value}"{" checked" if kind == value else ""}>
        <span>{glyph(icon)}{esc(label)}</span></label>"""

    def result(name):
        if not results or name not in results:
            return ""
        ok, what = results[name]
        mark = glyph("check" if ok else "close")
        return f'<p class="result {"ok" if ok else "bad"}">{mark}{esc(name.title())}: {esc(what)}</p>'

    anyway = ""
    if results and not all(ok for ok, _ in results.values()):
        anyway = f'<div class="later"><button name="go" value="force">Save Anyway</button></div>'
    inner = f"""<form method="post">{hidden(hub)}
      <div class="choice">
        {choice("home", "house", "Home Only", "Phones reach it on your home network only")}
        {choice("address", "globe", "My Address", "A reverse proxy or tunnel you run, with its own addresses")}
      </div>
      <div data-when="address" class="when">
        <div class="fields">
          <label class="field"><span class="label">Server</span><input type="text" name="server" value="{esc(server)}"
            placeholder="https://manga.example.com" inputmode="url" autocapitalize="none" spellcheck="false" aria-label="Server address"></label>
          <label class="field"><span class="label">Feed</span><input type="text" name="feed" value="{esc(feed)}"
            placeholder="https://manga-feed.example.com" inputmode="url" autocapitalize="none" spellcheck="false" aria-label="Feed address"></label>
        </div>
        {result("server")}{result("feed")}
      </div>
      {buttons("away")}{anyway}</form>"""
    return page(hub, "away", inner, error)


def extensions_step(hub, error=None):
    data = suwayomi_state(hub, query=REPOS) or {}
    nodes = ((data.get("extensionStores") or {}).get("nodes")) if data else None
    if nodes is None:
        rows = '<li class="none">Suwayomi isn\'t answering</li>'
    else:
        rows = "".join(f"""<li>{glyph("box")}<span class="rname"><b>{esc(n.get("name") or "Repository")}</b>
          <span title="{esc(n["indexUrl"])}">{esc(n["indexUrl"])}</span></span>
          <form method="post">{hidden(hub)}<input type="hidden" name="url" value="{esc(n["indexUrl"])}">
            <button class="iconbtn small danger" name="go" value="remove" title="Remove" aria-label="Remove">{glyph("trash")}</button></form></li>"""
                       for n in nodes) or '<li class="none">None yet</li>'
    inner = f"""<ul class="repos">{rows}</ul>
      <form method="post">{hidden(hub)}
        <div class="fields"><label class="field">{glyph("box")}<input type="text" name="url" placeholder="Repository address (index.json)"
          inputmode="url" autocapitalize="none" spellcheck="false" aria-label="Repository address"></label></div>
        <div class="row2"><button class="pill wide" name="go" value="add">{glyph("check")}<span>Add</span></button>
          <a class="pill primary wide" href="{next_link("extensions")}">{t("Continue")}</a></div>
      </form>"""
    return page(hub, "extensions", inner, error)


def device_step(hub, h):
    code = hub.new_invite("full", person=OWNER, minutes=connect.CODE_MINUTES)
    server, feed = connect.addresses_here(h.headers)
    link = connect.app_link(server, feed, code, False)
    qr = segno.make(link, error="m").svg_inline(scale=6, border=2, dark="#000", light="#fff", omitsize=True)
    inner = f"""<div class="qr">{qr}</div>
      <div class="code">{esc(code[:4])}-{esc(code[4:])}</div>
      <p class="added">{glyph("check")}Added</p>
      <form method="post">{hidden(hub)}
        <div class="row2"><a class="pill wide" href="{esc(link)}">{glyph("open")}{t("Open in Panelhouse")}</a>
          <button class="pill primary wide" name="go" value="save">Finish</button></div></form>
      <script>
        const poll = setInterval(async () => {{
          try {{
            const r = await fetch("{CONSOLE}/status?code={code}", {{cache: "no-store"}});
            const s = (await r.json()).state;
            if (s === "claimed") {{ document.getElementById("main").classList.add("claimed"); clearInterval(poll); }}
            if (s === "expired") location.reload();
          }} catch (e) {{}}
        }}, 2000);
      </script>"""
    return page(hub, "device", inner)


# -- requests (signed in; the console checked)

def handle(console, h, body, sub):
    hub = console.hub
    step = sub[len("/setup"):].strip("/")
    if not step:
        return h.redirect(f"{CONSOLE}/setup/{NAMES[0]}")
    if h.command == "POST":
        form = {k: v[0] for k, v in urllib.parse.parse_qs(body.decode("utf-8", "replace")).items()}
        if form.get("csrf") != hub.csrf() or not same_origin(h.headers):
            return h.respond(403, "text/plain; charset=utf-8", b"That form is out of date. Reload the page.")
        if step == "done":
            hub.set_setting("setup_done", "1")
            return h.redirect(CONSOLE + "/")
        if step in NAMES:
            return post(console, h, step, form)
    if step not in NAMES or h.command not in ("GET", "HEAD"):
        return h.respond(404, "text/plain; charset=utf-8", b"Not here.")
    return show(h, render(hub, h, step))


def show(h, html_page, status=200, headers=None):
    return h.respond(status, "text/html; charset=utf-8", html_page.encode(), headers)


def render(hub, h, step):
    if step == "name":
        return name_step(hub)
    if step == "password":
        return password_step(hub)
    if step == "away":
        return away_step(hub)
    if step == "extensions":
        return extensions_step(hub)
    return device_step(hub, h)


def post(console, h, step, form):
    hub = console.hub
    go = form.get("go", "save")
    following = next_link(step)
    if step == "name":
        name = " ".join((form.get("name") or "").split())[:40]
        if not name:
            return show(h, name_step(hub, "Give it a name.", ""), 400)
        hub.set_setting("server_name", name)
        return h.redirect(following)
    if step == "password":
        user = (form.get("user") or "").strip()
        password = form.get("password") or ""
        if not user or ":" in user:
            return show(h, password_step(hub, "Pick a username without a colon.", user), 400)
        if len(password) < MIN_PASSWORD:
            return show(h, password_step(hub, f"Use at least {MIN_PASSWORD} characters.", user), 400)
        if password != form.get("again"):
            return show(h, password_step(hub, "The two passwords don't match.", user), 400)
        hub.set_login(user, password)
        # Every session ended with the old password: this browser gets a new one
        return h.redirect(following, {"Set-Cookie": console.session_cookie(h)})
    if step == "away":
        if form.get("kind") != "address":
            hub.set_setting("away_kind", "")
            hub.set_setting("away_server", "")
            hub.set_setting("away_feed", "")
            return h.redirect(following)
        server, feed = clean_url(form.get("server")), clean_url(form.get("feed"))
        if not server or not feed:
            return show(h, away_step(hub, "Both addresses start with https:// (or http://).", form), 400)
        instance = hub.setting("instance")
        results = {"server": reaches(server, CONSOLE + "/ping", instance), "feed": reaches(feed, "/connect/ping", instance)}
        if go != "force" and not all(ok for ok, _ in results.values()):
            return show(h, away_step(hub, None, form, results), 200)
        hub.set_setting("away_kind", "address")
        hub.set_setting("away_server", server)
        hub.set_setting("away_feed", feed)
        return h.redirect(following)
    if step == "extensions":
        url = clean_url(form.get("url")) if go in ("add", "remove") else None
        if go in ("add", "remove"):
            if not url:
                return show(h, extensions_step(hub, "That isn't a web address."), 400)
            data = console.gql(REMOVE_REPO if go == "remove" else ADD_REPO, {"url": url})
            if data is None:
                return show(h, extensions_step(hub, "Suwayomi couldn't use that repository."), 400)
            return h.redirect(f"{CONSOLE}/setup/extensions")
        return h.redirect(following)
    # device: Finish
    hub.set_setting("setup_done", "1")
    return h.redirect(CONSOLE + "/")
