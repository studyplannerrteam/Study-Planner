"""storage.py — documentele încărcate, conversația cu AI-ul și nota rapidă.

Fișierele încărcate (.txt, .md, .pdf, .docx) stau în data/documents/,
iar informațiile despre ele (nume, cine le-a încărcat) stau în baza de date.
"""
import uuid
from datetime import datetime
from pathlib import Path

from werkzeug.utils import secure_filename

import database as db

DOCS_DIR = db.DATA_DIR / "documents"

ALLOWED_EXTENSIONS = {".txt", ".md", ".pdf", ".docx"}
MAX_DOC_CHARS = 300_000          # peste atât, documentul e considerat prea mare
MIN_DOC_CHARS = 20               # sub atât, documentul e considerat gol
CHAT_KEEP = 60                   # câte mesaje din chat păstrăm per utilizator


class DocumentError(Exception):
    """Probleme cu un document încărcat (tip greșit, gol, prea mare, lipsă)."""


def ensure_dirs():
    DOCS_DIR.mkdir(parents=True, exist_ok=True)


def new_id():
    """Un identificator scurt și unic, de ex. 'a3f9c210'."""
    return uuid.uuid4().hex[:10]


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


# ----------------------------------------------------------- Documente -----

def extract_text(path):
    """Extrage textul dintr-un fișier .txt / .md / .pdf / .docx."""
    path = Path(path)
    ext = path.suffix.lower()
    if not path.exists():
        raise DocumentError("Fișierul nu mai există pe disc.")

    try:
        if ext in (".txt", ".md"):
            try:
                return path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                return path.read_text(encoding="cp1250")   # diacritice Windows
        if ext == ".pdf":
            from pypdf import PdfReader
            reader = PdfReader(str(path))
            return "\n".join(page.extract_text() or "" for page in reader.pages)
        if ext == ".docx":
            import docx
            document = docx.Document(str(path))
            return "\n".join(p.text for p in document.paragraphs)
    except ImportError as e:
        raise DocumentError(f"Lipsește o bibliotecă pentru {ext}: {e.name}. "
                            "Rulează: pip install -r requirements.txt")
    except Exception as e:  # PDF stricat, docx invalid etc.
        raise DocumentError(f"Nu am putut citi fișierul: {e}")

    raise DocumentError(f"Tipul de fișier {ext} nu este acceptat.")


def save_document(user_id, file_storage):
    """Salvează un fișier încărcat din formular și întoarce informațiile despre el."""
    if file_storage is None or not file_storage.filename:
        raise DocumentError("Nu ai ales niciun fișier.")

    original = file_storage.filename
    ext = Path(original).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise DocumentError("Sunt acceptate doar fișiere .txt, .md, .pdf și .docx.")

    ensure_dirs()
    doc_id = new_id()
    stored = f"{doc_id}_{secure_filename(original) or 'document' + ext}"
    if not stored.lower().endswith(ext):
        stored += ext
    path = DOCS_DIR / stored
    file_storage.save(path)

    try:
        text = extract_text(path).strip()
        if len(text) < MIN_DOC_CHARS:
            raise DocumentError("Documentul este gol sau nu conține text "
                                "(un PDF scanat ca imagine nu are text).")
        if len(text) > MAX_DOC_CHARS:
            raise DocumentError("Documentul este prea mare (peste 300.000 de caractere). "
                                "Împarte-l în capitole.")
    except DocumentError:
        path.unlink(missing_ok=True)
        raise

    meta = {"id": doc_id, "name": original, "file": stored, "chars": len(text),
            "words": len(text.split()), "uploaded": now_iso()}
    db.execute("INSERT INTO documents (id, user_id, name, file, chars, words, uploaded) "
               "VALUES (?, ?, ?, ?, ?, ?, ?)",
               (doc_id, user_id, meta["name"], stored, meta["chars"], meta["words"], meta["uploaded"]))
    return meta


def list_documents(user_id):
    return [dict(r) for r in db.query(
        "SELECT * FROM documents WHERE user_id = ? ORDER BY uploaded DESC", (user_id,))]


def get_document(user_id, doc_id):
    row = db.query("SELECT * FROM documents WHERE id = ? AND user_id = ?", (doc_id, user_id), one=True)
    return dict(row) if row else None


def get_document_text(user_id, doc_id):
    meta = get_document(user_id, doc_id)
    if meta is None:
        raise DocumentError("Documentul nu a fost găsit.")
    return extract_text(DOCS_DIR / meta["file"])


def delete_document(user_id, doc_id):
    meta = get_document(user_id, doc_id)
    if meta:
        (DOCS_DIR / meta["file"]).unlink(missing_ok=True)
        db.execute("DELETE FROM documents WHERE id = ? AND user_id = ?", (doc_id, user_id))


def delete_files(file_names):
    for name in file_names:
        (DOCS_DIR / name).unlink(missing_ok=True)


# ---------------------------------------------------------------- Chat -----

def chat_history(user_id):
    rows = db.query("SELECT role, content, doc FROM chat WHERE user_id = ? ORDER BY id", (user_id,))
    return [dict(r) for r in rows]


def add_chat(user_id, role, content, doc=""):
    db.execute("INSERT INTO chat (user_id, role, content, doc) VALUES (?, ?, ?, ?)",
               (user_id, role, content, doc))
    # păstrăm doar ultimele CHAT_KEEP mesaje
    db.execute("DELETE FROM chat WHERE user_id = ? AND id NOT IN "
               "(SELECT id FROM chat WHERE user_id = ? ORDER BY id DESC LIMIT ?)",
               (user_id, user_id, CHAT_KEEP))


def clear_chat(user_id):
    db.execute("DELETE FROM chat WHERE user_id = ?", (user_id,))


# ---------------------------------------------------------- Notă rapidă -----

def get_note(user_id):
    row = db.query("SELECT text FROM notes WHERE user_id = ?", (user_id,), one=True)
    return row["text"] if row else ""


def save_note(user_id, text):
    db.execute("INSERT INTO notes (user_id, text) VALUES (?, ?) "
               "ON CONFLICT(user_id) DO UPDATE SET text = excluded.text", (user_id, text[:600]))
