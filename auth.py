"""auth.py — conturi de utilizator și modul vizitator.

Cum funcționează:
- Cine intră prima dată primește automat un profil de VIZITATOR (un rând în users cu
  is_guest = 1). Browserul îl ține minte printr-un cookie de sesiune.
- Vizitatorul poate folosi tot. Datele lui se salvează în baza de date ca la oricine.
- Dacă își face cont, profilul de vizitator devine cont (aceleași date, nimic nu se pierde).
- Dacă se autentifică într-un cont existent, datele de vizitator se mută în acel cont.
- Parolele NU se salvează în clar, ci ca hash (werkzeug.security).
"""
import re
from datetime import datetime, timedelta

from werkzeug.security import check_password_hash, generate_password_hash

import database as db

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.]{3,30}$")
GUEST_MAX_AGE_DAYS = 30


class AuthError(Exception):
    """Date de autentificare greșite sau invalide."""


def _now():
    return datetime.now().isoformat(timespec="seconds")


class User:
    def __init__(self, row):
        self.id = row["id"]
        self.username = row["username"]
        self.display_name = row["display_name"]
        self.is_guest = bool(row["is_guest"])

    @property
    def initials(self):
        parts = self.display_name.split()
        return "".join(p[0] for p in parts[:2]).upper() or "?"

    @staticmethod
    def get(user_id):
        row = db.query("SELECT * FROM users WHERE id = ?", (user_id,), one=True)
        return User(row) if row else None


# ------------------------------------------------------------- vizitator -----

def create_guest():
    now = _now()
    return db.execute(
        "INSERT INTO users (display_name, is_guest, created, last_seen) VALUES ('Vizitator', 1, ?, ?)",
        (now, now))


def touch(user_id):
    db.execute("UPDATE users SET last_seen = ? WHERE id = ?", (_now(), user_id))


def guest_has_data(user_id):
    for table in db.USER_TABLES:
        if db.query(f"SELECT 1 FROM {table} WHERE user_id = ? LIMIT 1", (user_id,), one=True):
            return True
    return False


def cleanup_old_guests():
    """Șterge vizitatorii nefolosiți de peste 30 de zile. Întoarce fișierele lor de șters."""
    limit = (datetime.now() - timedelta(days=GUEST_MAX_AGE_DAYS)).isoformat(timespec="seconds")
    old = db.query("SELECT id FROM users WHERE is_guest = 1 AND last_seen < ?", (limit,))
    files = []
    for row in old:
        files += [r["file"] for r in db.query("SELECT file FROM documents WHERE user_id = ?", (row["id"],))]
        db.execute("DELETE FROM users WHERE id = ?", (row["id"],))   # restul se șterge în cascadă
    return files


# ------------------------------------------------------------- conturi -----

def _validate(username, password, display_name=None):
    username = (username or "").strip()
    if not USERNAME_RE.match(username):
        raise AuthError("Numele de utilizator trebuie să aibă 3–30 de caractere: litere, cifre, „_” sau „.”.")
    if len(password or "") < 6:
        raise AuthError("Parola trebuie să aibă cel puțin 6 caractere.")
    if display_name is not None:
        display_name = display_name.strip()
        if not display_name:
            raise AuthError("Scrie numele tău (așa cum vrei să apară în aplicație).")
        if len(display_name) > 40:
            raise AuthError("Numele afișat are maximum 40 de caractere.")
    return username, display_name


def register(username, password, password2, display_name, guest_id=None):
    """Creează un cont. Dacă există un profil de vizitator, îl transformă în cont."""
    username, display_name = _validate(username, password, display_name)
    if password != password2:
        raise AuthError("Parolele nu coincid.")
    if db.query("SELECT 1 FROM users WHERE username = ?", (username,), one=True):
        raise AuthError("Numele de utilizator este deja folosit.")

    pw_hash = generate_password_hash(password)
    guest = User.get(guest_id) if guest_id else None
    if guest and guest.is_guest:
        db.execute("UPDATE users SET username = ?, password_hash = ?, display_name = ?, "
                   "is_guest = 0, last_seen = ? WHERE id = ?",
                   (username, pw_hash, display_name, _now(), guest.id))
        return guest.id
    now = _now()
    return db.execute("INSERT INTO users (username, password_hash, display_name, is_guest, created, last_seen) "
                      "VALUES (?, ?, ?, 0, ?, ?)", (username, pw_hash, display_name, now, now))


def login(username, password, guest_id=None):
    """Verifică parola. Dacă vizitatorul avea date, le mută în cont. Întoarce id-ul contului."""
    row = db.query("SELECT * FROM users WHERE username = ? AND is_guest = 0",
                   ((username or "").strip(),), one=True)
    if row is None or not check_password_hash(row["password_hash"], password or ""):
        raise AuthError("Nume de utilizator sau parolă greșită.")

    if guest_id and guest_id != row["id"]:
        guest = User.get(guest_id)
        if guest and guest.is_guest:
            merge_guest(guest.id, row["id"])
    touch(row["id"])
    return row["id"]


def merge_guest(guest_id, user_id):
    """Mută tot ce a lucrat vizitatorul în contul utilizatorului, apoi șterge vizitatorul."""
    statements = [(f"UPDATE {t} SET user_id = ? WHERE user_id = ?", (user_id, guest_id))
                  for t in db.USER_TABLES]
    # nota rapidă: o păstrăm pe a vizitatorului doar dacă în cont nu există deja una
    statements.append(("INSERT OR IGNORE INTO notes (user_id, text) "
                       "SELECT ?, text FROM notes WHERE user_id = ? AND text != ''", (user_id, guest_id)))
    statements.append(("DELETE FROM users WHERE id = ?", (guest_id,)))
    db.execute_many(statements)


def change_display_name(user_id, name):
    name = (name or "").strip()
    if not name or len(name) > 40:
        raise AuthError("Numele afișat trebuie să aibă 1–40 de caractere.")
    db.execute("UPDATE users SET display_name = ? WHERE id = ?", (name, user_id))
