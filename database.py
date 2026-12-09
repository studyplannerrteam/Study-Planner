"""Conexiunea la baza de date SQLite și crearea tabelelor."""
import sqlite3
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
DB_PATH = DATA_DIR / "study_planner.db"

USER_TABLES = ["exams", "tasks", "documents", "decks", "quizzes", "results", "chat"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT UNIQUE COLLATE NOCASE,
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
    options  TEXT NOT NULL,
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
    wrong_chapters TEXT NOT NULL DEFAULT '[]'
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
"""


def connect():
    DATA_DIR.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = connect()
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()


def query(sql, params=()):
    """Execută un SELECT și întoarce lista de rânduri."""
    conn = connect()
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return rows


def query_one(sql, params=()):
    """Execută un SELECT și întoarce primul rând sau None."""
    rows = query(sql, params)
    if rows:
        return rows[0]
    return None


def execute(sql, params=()):
    """Execută un INSERT, UPDATE sau DELETE și întoarce id-ul rândului inserat."""
    conn = connect()
    cursor = conn.execute(sql, params)
    conn.commit()
    conn.close()
    return cursor.lastrowid


def execute_many(statements):
    """Execută mai multe comenzi într-o singură tranzacție."""
    conn = connect()
    try:
        for sql, params in statements:
            conn.execute(sql, params)
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise
    finally:
        conn.close()
