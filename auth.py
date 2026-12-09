"""Conturi de utilizator, autentificare și profiluri de vizitator."""
import re
from datetime import datetime, timedelta

from werkzeug.security import check_password_hash, generate_password_hash

import database as db

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.]{3,30}$")
GUEST_MAX_DAYS = 30


class AuthError(Exception):
    pass


def now():
    return datetime.now().isoformat(timespec="seconds")


class User:
    def __init__(self, row):
        self.id = row["id"]
        self.username = row["username"]
        self.display_name = row["display_name"]
        self.is_guest = row["is_guest"] == 1

    @property
    def initials(self):
        words = self.display_name.split()
        letters = ""
        for word in words[:2]:
            letters += word[0]
        return letters.upper()

    @staticmethod
    def get(user_id):
        row = db.query_one("SELECT * FROM users WHERE id = ?", (user_id,))
        if row is None:
            return None
        return User(row)


def create_guest():
    return db.execute(
        "INSERT INTO users (display_name, is_guest, created, last_seen) VALUES ('Vizitator', 1, ?, ?)",
        (now(), now()),
    )


def touch(user_id):
    db.execute("UPDATE users SET last_seen = ? WHERE id = ?", (now(), user_id))


def guest_has_data(user_id):
    for table in db.USER_TABLES:
        row = db.query_one(f"SELECT 1 FROM {table} WHERE user_id = ? LIMIT 1", (user_id,))
        if row is not None:
            return True
    return False


def cleanup_old_guests():
    """Șterge vizitatorii inactivi și întoarce lista fișierelor lor."""
    limit = (datetime.now() - timedelta(days=GUEST_MAX_DAYS)).isoformat(timespec="seconds")
    old_guests = db.query("SELECT id FROM users WHERE is_guest = 1 AND last_seen < ?", (limit,))

    files = []
    for guest in old_guests:
        for doc in db.query("SELECT file FROM documents WHERE user_id = ?", (guest["id"],)):
            files.append(doc["file"])
        db.execute("DELETE FROM users WHERE id = ?", (guest["id"],))
    return files


def validate_username(username):
    if not USERNAME_PATTERN.match(username):
        raise AuthError("Numele de utilizator trebuie să aibă 3–30 de caractere: litere, cifre, „_” sau „.”.")


def validate_password(password, password2):
    if len(password) < 6:
        raise AuthError("Parola trebuie să aibă cel puțin 6 caractere.")
    if password != password2:
        raise AuthError("Parolele nu coincid.")


def validate_display_name(name):
    if not name:
        raise AuthError("Scrie numele tău.")
    if len(name) > 40:
        raise AuthError("Numele afișat are maximum 40 de caractere.")


def register(username, password, password2, display_name, guest_id=None):
    """Creează un cont. Profilul de vizitator, dacă există, devine contul nou."""
    username = (username or "").strip()
    display_name = (display_name or "").strip()
    password = password or ""

    validate_display_name(display_name)
    validate_username(username)
    validate_password(password, password2)

    if db.query_one("SELECT 1 FROM users WHERE username = ?", (username,)):
        raise AuthError("Numele de utilizator este deja folosit.")

    password_hash = generate_password_hash(password)
    guest = User.get(guest_id) if guest_id else None

    if guest is not None and guest.is_guest:
        db.execute(
            "UPDATE users SET username = ?, password_hash = ?, display_name = ?, is_guest = 0, last_seen = ? "
            "WHERE id = ?",
            (username, password_hash, display_name, now(), guest.id),
        )
        return guest.id

    return db.execute(
        "INSERT INTO users (username, password_hash, display_name, is_guest, created, last_seen) "
        "VALUES (?, ?, ?, 0, ?, ?)",
        (username, password_hash, display_name, now(), now()),
    )


def login(username, password, guest_id=None):
    """Verifică datele de autentificare și mută în cont datele vizitatorului."""
    username = (username or "").strip()
    row = db.query_one("SELECT * FROM users WHERE username = ? AND is_guest = 0", (username,))

    if row is None or not check_password_hash(row["password_hash"], password or ""):
        raise AuthError("Nume de utilizator sau parolă greșită.")

    user_id = row["id"]
    if guest_id and guest_id != user_id:
        guest = User.get(guest_id)
        if guest is not None and guest.is_guest:
            merge_guest(guest.id, user_id)

    touch(user_id)
    return user_id


def merge_guest(guest_id, user_id):
    statements = []
    for table in db.USER_TABLES:
        statements.append((f"UPDATE {table} SET user_id = ? WHERE user_id = ?", (user_id, guest_id)))

    statements.append((
        "INSERT OR IGNORE INTO notes (user_id, text) SELECT ?, text FROM notes WHERE user_id = ? AND text != ''",
        (user_id, guest_id),
    ))
    statements.append(("DELETE FROM users WHERE id = ?", (guest_id,)))
    db.execute_many(statements)


def change_display_name(user_id, name):
    name = (name or "").strip()
    validate_display_name(name)
    db.execute("UPDATE users SET display_name = ? WHERE id = ?", (name, user_id))
