"""database.py — baza de date SQLite (fișierul data/study_planner.db).

SQLite vine inclus în Python (modulul sqlite3), nu trebuie instalat nimic.
Fiecare tabel are coloana user_id, așa că fiecare utilizator își vede doar datele lui.
"""
import sqlite3
from contextlib import closing
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "study_planner.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT UNIQUE COLLATE NOCASE,      -- NULL pentru vizitatori
    password_hash TEXT,
    display_name  TEXT NOT NULL DEFAULT 'Vizitator',
    is_guest      INTEGER NOT NULL DEFAULT 1,
    created       TEXT NOT NULL,
    last_seen     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS exams (
    id      TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title   TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    date    TEXT NOT NULL,
    time    TEXT NOT NULL DEFAULT '',
    notes   TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS tasks (
    id       TEXT PRIMARY KEY,
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title    TEXT NOT NULL,
    subject  TEXT NOT NULL DEFAULT '',
    due      TEXT NOT NULL DEFAULT '',
    priority TEXT NOT NULL DEFAULT 'medium',
    done     INTEGER NOT NULL DEFAULT 0,
    created  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    id       TEXT PRIMARY KEY,
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name     TEXT NOT NULL,
    file     TEXT NOT NULL,
    chars    INTEGER NOT NULL,
    words    INTEGER NOT NULL,
    uploaded TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS decks (
    id      TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title   TEXT NOT NULL,
    source  TEXT NOT NULL DEFAULT '',
    created TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cards (
    id       TEXT PRIMARY KEY,
    deck_id  TEXT NOT NULL REFERENCES decks(id) ON DELETE CASCADE,
    front    TEXT NOT NULL,
    back     TEXT NOT NULL,
    known    INTEGER NOT NULL DEFAULT 0,
    position INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS quizzes (
    id      TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title   TEXT NOT NULL,
    source  TEXT NOT NULL DEFAULT '',
    created TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS questions (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    quiz_id  TEXT NOT NULL REFERENCES quizzes(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    question TEXT NOT NULL,
    options  TEXT NOT NULL,          -- lista celor 4 variante, salvată ca JSON
    answer   TEXT NOT NULL,
    chapter  TEXT NOT NULL DEFAULT 'General'
);

CREATE TABLE IF NOT EXISTS results (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    quiz_id        TEXT,
    title          TEXT NOT NULL,
    date           TEXT NOT NULL,
    score          INTEGER NOT NULL,
    total          INTEGER NOT NULL,
    percent        INTEGER NOT NULL,
    wrong_chapters TEXT NOT NULL DEFAULT '[]'   -- JSON
);

CREATE TABLE IF NOT EXISTS chat (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role    TEXT NOT NULL,
    content TEXT NOT NULL,
    doc     TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS notes (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    text    TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_exams_user   ON exams(user_id);
CREATE INDEX IF NOT EXISTS idx_tasks_user   ON tasks(user_id);
CREATE INDEX IF NOT EXISTS idx_docs_user    ON documents(user_id);
CREATE INDEX IF NOT EXISTS idx_decks_user   ON decks(user_id);
CREATE INDEX IF NOT EXISTS idx_cards_deck   ON cards(deck_id);
CREATE INDEX IF NOT EXISTS idx_quiz_user    ON quizzes(user_id);
CREATE INDEX IF NOT EXISTS idx_q_quiz       ON questions(quiz_id);
CREATE INDEX IF NOT EXISTS idx_results_user ON results(user_id);
CREATE INDEX IF NOT EXISTS idx_chat_user    ON chat(user_id);
"""

# Tabelele care au coloana user_id (folosite la mutarea datelor vizitator -> cont)
USER_TABLES = ["exams", "tasks", "documents", "decks", "quizzes", "results", "chat"]


def connect():
    DATA_DIR.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row             # rândurile se citesc ca dicționare: row["title"]
    conn.execute("PRAGMA foreign_keys = ON")   # ON DELETE CASCADE funcționează doar cu asta
    return conn


def init_db():
    with closing(connect()) as conn:
        conn.executescript(SCHEMA)
        conn.commit()


def query(sql, params=(), one=False):
    """SELECT: întoarce o listă de rânduri (sau un singur rând / None dacă one=True)."""
    with closing(connect()) as conn:
        rows = conn.execute(sql, params).fetchall()
    if one:
        return rows[0] if rows else None
    return rows


def execute(sql, params=()):
    """INSERT / UPDATE / DELETE. Întoarce id-ul ultimului rând inserat."""
    with closing(connect()) as conn:
        cur = conn.execute(sql, params)
        conn.commit()
        return cur.lastrowid


def execute_many(statements):
    """Mai multe comenzi într-o singură tranzacție: ori merg toate, ori niciuna."""
    with closing(connect()) as conn:
        try:
            for sql, params in statements:
                conn.execute(sql, params)
            conn.commit()
        except sqlite3.Error:
            conn.rollback()
            raise
