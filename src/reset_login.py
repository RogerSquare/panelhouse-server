"""Forgot the console's password? This clears the login set in the console's Setup, so the login in .env
(AUTH_USERNAME, AUTH_PASSWORD) signs in again. Every browser is signed out; devices keep working.

    docker compose exec panelhouse python reset_login.py
    docker compose restart panelhouse
"""
import os
import sqlite3

db = sqlite3.connect(os.environ.get("HUB_DB", "/hub/hub.db"))
cleared = db.execute("DELETE FROM settings WHERE key IN ('login_user', 'login_hash')").rowcount
db.commit()
if cleared:
    print("Cleared the console's own login. Restart (docker compose restart panelhouse), then sign in with the "
          "login in .env.")
else:
    print("The console has no login of its own: sign in with the login in .env (AUTH_USERNAME, AUTH_PASSWORD).")
