"""Takes the console screenshots in docs/images from the demo (tools/demo.py): made-up people, no real server.

    pip install playwright segno
    python tools/screenshots.py                  # uses Google Chrome if it's installed
    python tools/screenshots.py --browser chromium   # or Playwright's own (playwright install chromium first)

The pages are opened at http://panelhouse.local:4567 (mapped to this machine inside the browser only), so the
addresses on them read panelhouse.local instead of this machine's own.
"""
import argparse
import os
import subprocess
import sys
import time
import urllib.request

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "images")
BASE = "http://panelhouse.local:4567/panelhouse"
SIZES = {"phone": {"width": 390, "height": 844}, "phone-fit": {"width": 390, "height": 560},
         "desktop": {"width": 1280, "height": 1000}}


def start_demo(*flags):
    demo = subprocess.Popen([sys.executable, os.path.join(ROOT, "tools", "demo.py"), *flags],
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    for _ in range(50):
        try:
            urllib.request.urlopen("http://127.0.0.1:4567/panelhouse/ping", timeout=1)
            return demo
        except Exception:
            time.sleep(0.2)
    demo.kill()
    raise SystemExit("The demo didn't start: " + demo.stderr.read().decode())


def sign_in(page):
    page.goto(BASE + "/login")
    page.fill('input[name="username"]', "demo")
    page.fill('input[name="password"]', "demo-password")
    page.press('input[name="password"]', "Enter")
    page.wait_for_load_state("networkidle")


def away_address(page):
    page.click("text=My Address")
    page.fill('input[name="server"]', "https://manga.example.com")
    page.fill('input[name="feed"]', "https://feed.example.com")
    page.click("h1")  # out of the field, so it shows the address from its start


def open_person(page):
    page.click('.prow[data-person="2"] summary')


def selecting(page):
    page.click("[data-select]")
    for person in (4, 7, 9):
        page.check(f'.prow[data-person="{person}"] .pick input')


def first_rows(page):
    """The README's picture: the first six people, so the list ends on its own rounded corner."""
    page.add_style_tag(content=".prow:nth-child(n+7), .more { display: none !important; }")


def guest_invite(page):
    page.fill('#invite input[name="name"]', "Riley Moore")
    page.click("#invite button.primary")
    page.wait_for_load_state("networkidle")


# (file name, path, size, whole page (or a CSS selector to end the picture below), themes, before the shot)
FRESH = [
    ("login", "/login", "phone-fit", True, ("light",), None),
    ("setup-name", "/setup/name", "phone-fit", True, ("light",), None),
    ("setup-password", "/setup/password", "phone-fit", True, ("light",), None),
    ("setup-away", "/setup/away", "phone-fit", True, ("light",), None),
    ("setup-away-address", "/setup/away", "phone-fit", True, ("light",), away_address),
    ("setup-extensions", "/setup/extensions", "phone-fit", True, ("light",), None),
    ("setup-device", "/setup/device", "phone-fit", True, ("light",), None),
]
SET_UP = [
    ("console", "/", "desktop", ".plist", ("light", "dark"), first_rows),
    ("console-phone", "/", "phone", False, ("light",), None),
    ("person", "/", "phone", False, ("light",), open_person),
    ("select", "/", "phone", False, ("light",), selecting),
    ("invite", "/?invite=1", "phone", False, ("light",), None),
    ("invite-qr", "/?invite=1", "phone-fit", True, ("light",), guest_invite),
    ("add-device", "/connect", "phone-fit", True, ("light",), None),
]


def shoot(browser, shots):
    for theme in ("light", "dark"):
        for size in SIZES:
            todo = [s for s in shots if s[2] == size and theme in s[4]]
            if not todo:
                continue
            context = browser.new_context(viewport=SIZES[size], device_scale_factor=2, color_scheme=theme)
            page = context.new_page()
            sign_in(page)
            for name, path, _, full, _, before in todo:
                page.goto(BASE + path)
                page.wait_for_load_state("networkidle")
                if before:
                    before(page)
                page.wait_for_timeout(300)
                file = os.path.join(OUT, f"{name}{'-dark' if theme == 'dark' else ''}.png")
                if isinstance(full, str):  # end just below that element, so the picture doesn't cut through it
                    bottom = page.locator(full).bounding_box()
                    clip = {"x": 0, "y": 0, "width": SIZES[size]["width"], "height": bottom["y"] + bottom["height"] + 24}
                    page.screenshot(path=file, clip=clip, full_page=True, animations="disabled")
                else:
                    page.screenshot(path=file, full_page=full, animations="disabled")
                print("  ", os.path.relpath(file, ROOT))
            context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--browser", default="chrome", help="chrome (installed Google Chrome) or chromium")
    args = parser.parse_args()
    os.makedirs(OUT, exist_ok=True)
    with sync_playwright() as p:
        options = {"args": ["--host-resolver-rules=MAP panelhouse.local 127.0.0.1"]}
        if args.browser != "chromium":
            options["channel"] = args.browser
        browser = p.chromium.launch(**options)
        for flags, shots in ((["--fresh"], FRESH), ([], SET_UP)):
            demo = start_demo(*flags)
            try:
                print("A new server:" if flags else "A server with people:")
                shoot(browser, shots)
            finally:
                demo.kill()
                demo.wait()
        browser.close()


if __name__ == "__main__":
    main()
